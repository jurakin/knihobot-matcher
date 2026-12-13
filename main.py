import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import aiohttp
import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from rich.markup import escape
from rich.table import Table

from src.adonis import AdonisClient
from src.bazos import BazosAdvert, BazosClient
from src.claude import CatalogServer, ClaudeClient
from src.consts import USER_AGENT, console
from src.excel import write_book_report
from src.plan import AdvertPlan
from src.store import Store

WORKERS = 4

BA = "811 01"

URLS = [
    "https://knihy.bazos.sk/inzerat/198421424/stare-knihy.php",
]

# urls_to_process = scrape(
#     query="colleen",
#     # city_code=Location.BA,
#     # radius_km=30,
#     order=Order.DATE_DESC,
# )


@dataclass
class Run:
    """What the workers share: the store, counters for the summary and the plans for the report."""

    store: Store
    counts: Counter[str] = field(default_factory=Counter)
    plans: list[AdvertPlan] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    durations: list[float] = field(default_factory=list)  # seconds per processed advert


async def find_adverts(send: MemoryObjectSendStream[BazosAdvert], bazos: BazosClient, run: Run):
    queued: set[int] = set()  # the same advert can show up on two pages when new ones shift the offset

    async with send:
        async for advert_info in bazos.query(zip_code="811 01", distance=30):
            if advert_info.url in run.store or advert_info.id in queued:
                continue

            queued.add(advert_info.id)

            try:
                advert = await bazos.detail(advert_info.id)

            except Exception:
                console.print(
                    f"[bold red]✗ Download failed[/] [link={advert_info.url}]{escape(advert_info.url)}[/link]"
                )
                console.print_exception(max_frames=5)
                run.counts["failed"] += 1
                continue

            await send.send(advert)


async def send_advert_urls(send: MemoryObjectSendStream[BazosAdvert], bazos: BazosClient, urls: list[str], run: Run):
    async with send:
        for url in urls:
            try:
                advert = await bazos.from_url(url)

            except Exception:
                console.print(f"[bold red]✗ Download failed[/] [link={url}]{escape(url)}[/link]")
                console.print_exception(max_frames=5)
                run.counts["failed"] += 1
                continue

            await send.send(advert)


async def process_advert(advert: BazosAdvert, claude: ClaudeClient, adonis: AdonisClient, run: Run) -> str:
    """Returns the status for the summary. Each outcome is printed in one go, so workers don't interleave."""
    link = f"[link={advert.url}]{escape(advert.title)}[/link]"

    console.rule(f"Processing {link}", align="left", style="cyan")

    if not advert.images:
        console.print(f"[red]✗ No images[/] {link}")
        run.store.mark(advert, "denied", note="No images")
        return "denied"

    match = await claude.match_advert_to_catalog(advert)

    if not match.is_interesting:
        console.print(f"[red]✗ Not books[/] {link}  [dim]{escape(match.comment)}[/]")
        run.store.mark(advert, "denied", note=match.comment)
        return "denied"

    advert_plan = await AdvertPlan.from_advert_and_claude_match(adonis, advert, match)
    status = "profitable" if advert_plan.is_profitable else "skipped"

    console.print()
    console.rule(link, align="left", style="cyan")
    advert_plan.print()

    run.store.mark(advert, status, note=match.comment, plan=advert_plan)
    run.plans.append(advert_plan)

    return status


async def worker(receive: MemoryObjectReceiveStream[BazosAdvert], claude: ClaudeClient, adonis: AdonisClient, run: Run):
    async with receive:
        async for advert in receive:
            started = time.monotonic()

            try:
                status = await process_advert(advert, claude, adonis, run)

                run.counts[status] += 1

            except Exception:
                # Not recorded in the store, so it's retried next run.
                console.print(
                    f"[bold red]✗ Failed[/] [link={advert.url}]{escape(advert.url)}[/link] [dim](will retry next run)[/]"
                )
                console.print_exception(max_frames=5)
                run.counts["failed"] += 1

            finally:
                run.store.save()

                elapsed = time.monotonic() - started
                run.durations.append(elapsed)
                console.print(f"[dim]⏱  {elapsed:.1f}s[/] [link={advert.url}]{escape(advert.title)}[/link]")
                console.print(f"[dim]   {adonis.adonis_semaphore}; {adonis.cdn_semaphore}[/]")


def print_summary(run: Run, adonis: AdonisClient):
    console.print()
    console.rule("[bold cyan]Summary")

    summary = Table(show_header=False, box=None, padding=(0, 2))
    summary.add_row("[green]✓ Profitable", str(run.counts["profitable"]))
    summary.add_row("[yellow]– Not profitable", str(run.counts["skipped"]))
    summary.add_row("[red]✗ Not books", str(run.counts["denied"]))
    summary.add_row("[bold red]✗ Failed", str(run.counts["failed"]))

    minutes, seconds = divmod(int(time.monotonic() - run.started), 60)
    summary.add_row("[dim]⏱  Time", f"[dim]{minutes} min {seconds} s[/]")
    if run.durations:
        average = sum(run.durations) / len(run.durations)
        summary.add_row("[dim]⏱  Per advert", f"[dim]{average:.1f} s average, {max(run.durations):.1f} s max[/]")

    profitable = [p for p in run.plans if p.is_profitable]
    if profitable:
        summary.add_row("[bold]Total cost", f"{sum(p.cost for p in profitable):.2f} €")
        summary.add_row("[bold]Total profit", f"[bold green]{sum(p.profit for p in profitable):.2f} €[/]")

    for name, cached in (("Mother cache", adonis.mother_detail), ("Granny cache", adonis.grandmother_detail)):
        info = cached.cache_info()
        lookups = info.hits + info.misses
        rate = f" ({info.hits / lookups:.0%} hits)" if lookups else ""
        summary.add_row(f"[dim]{name}", f"[dim]{info.hits} hits, {info.misses} misses, {info.currsize} cached{rate}[/]")

    console.print(summary)

    path = write_book_report(f"report_{datetime.now():%Y%m%d_%H%M%S}.xlsx", run.plans)
    if path:
        console.print(f"[bold green]Report:[/] [link=file://{Path(path).resolve()}]{path}[/link]")
    else:
        console.print("[yellow]No profitable adverts, no report.[/]")


async def main():
    run = Run(Store.load())
    console.rule("[bold cyan]Bookbot")
    console.print(f"[dim]{len(run.store)} adverts already seen[/]")

    async with aiohttp.ClientSession(
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=10),
    ) as session:
        bazos = BazosClient(session)
        adonis = AdonisClient(session)
        claude = ClaudeClient(session, CatalogServer(adonis))

        send, receive = anyio.create_memory_object_stream[BazosAdvert](8)

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(find_adverts, send, bazos, run)

                for _ in range(WORKERS):
                    group.start_soon(worker, receive.clone(), claude, adonis, run)

                receive.close()  # leave open only the clones

        finally:
            run.store.save()
            print_summary(run, adonis)


if __name__ == "__main__":
    try:
        anyio.run(main)
    except KeyboardInterrupt:
        console.print("Cancelled by user.")
