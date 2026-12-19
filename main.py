import time
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import aiohttp
import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from claude_agent_sdk import ClaudeSDKError
from rich.markup import escape
from rich.table import Table

from src.adonis import AdonisClient
from src.bazos import BazosClient
from src.bazos.types import BazosAdvert, BazosAdvertInfo
from src.claude import CatalogServer, ClaudeClient
from src.consts import USER_AGENT, console
from src.excel import write_book_report
from src.plan import AdvertPlan
from src.store import Store

WORKERS = 4


@dataclass
class App:
    store: Store
    counts: Counter[str] = field(default_factory=Counter)
    plans: list[AdvertPlan] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    durations: list[float] = field(default_factory=list)  # seconds per processed advert


async def find_adverts(
    send: MemoryObjectSendStream[BazosAdvert],
    bazos: BazosClient,
    advert_generator: AsyncIterator[BazosAdvertInfo],
    app: App,
):
    # the same advert can show up on two pages when new ones shift the offset
    queued = set[int]()

    async with send:
        async for advert_info in advert_generator:
            if advert_info.url in app.store or advert_info.id in queued:
                continue

            queued.add(advert_info.id)

            try:
                advert = await bazos.detail(advert_info.id)

            except Exception:  # noqa: BLE001
                console.print(f"[bold red]✗ Download failed[/] [link={advert_info.url}]{escape(advert_info.url)}[/]")
                console.print_exception(max_frames=5)
                app.counts["failed"] += 1
                continue

            await send.send(advert)


async def adverts_from_urls(send: MemoryObjectSendStream[BazosAdvert], bazos: BazosClient, urls: list[str], app: App):
    async with send:
        for url in urls:
            try:
                advert = await bazos.from_url(url)

            except Exception:  # noqa: BLE001
                console.print(f"[bold red]✗ Download failed[/] [link={url}]{escape(url)}[/link]")
                console.print_exception(max_frames=5)
                app.counts["failed"] += 1
                continue

            await send.send(advert)


async def worker(receive: MemoryObjectReceiveStream[BazosAdvert], claude: ClaudeClient, adonis: AdonisClient, app: App):
    async with receive:
        async for advert in receive:
            started = time.monotonic()
            link = f"[link={advert.url}]{escape(advert.title)}[/]"

            console.rule(f"Processing {link}", align="left", style="cyan")

            try:
                if not advert.images:
                    console.print(f"[red]✗ No images[/] {link}")
                    app.store.mark(advert, "denied", note="No images")
                    app.counts["denied"] += 1
                    continue

                match = await claude.match_advert_to_catalog(advert)

                if not match.is_interesting:
                    console.print(f"[red]✗ Not books[/] {link}  [dim]{escape(match.comment)}[/]")
                    app.store.mark(advert, "denied", note=match.comment)
                    app.counts["denied"] += 1
                    continue

                advert_plan = await AdvertPlan.from_advert_and_claude_match(adonis, advert, match)
                status = "profitable" if advert_plan.is_profitable else "skipped"

                console.print()
                console.rule(link, align="left", style="cyan")
                advert_plan.print()

                app.store.mark(advert, status, note=match.comment, plan=advert_plan)
                app.counts[status] += 1
                app.plans.append(advert_plan)

            except ClaudeSDKError:
                # something bad happened so end the app gracefully
                raise

            except Exception:  # noqa: BLE001
                # Not recorded in the store, so it's retried next run.
                console.print(
                    f"[bold red]✗ Failed[/] [link={advert.url}]{escape(advert.url)}[/link] [dim](will retry next run)[/]"
                )
                console.print_exception(max_frames=5)
                app.counts["failed"] += 1

            finally:
                app.store.save()

                elapsed = time.monotonic() - started
                app.durations.append(elapsed)
                console.print(f"[dim]⏱  {elapsed:.1f}s[/] [link={advert.url}]{escape(advert.title)}[/link]")


def print_summary(adonis: AdonisClient, app: App):
    console.print()
    console.rule("[bold cyan]Summary")

    summary = Table(show_header=False, box=None, padding=(0, 2))
    summary.add_row("[green]✓ Profitable", str(app.counts["profitable"]))
    summary.add_row("[yellow]– Not profitable", str(app.counts["skipped"]))
    summary.add_row("[red]✗ Not books", str(app.counts["denied"]))
    summary.add_row("[bold red]✗ Failed", str(app.counts["failed"]))

    minutes, seconds = divmod(int(time.monotonic() - app.started), 60)
    summary.add_row("[dim]⏱  Time", f"[dim]{minutes} min {seconds} s[/]")
    if app.durations:
        average = sum(app.durations) / len(app.durations)
        summary.add_row("[dim]⏱  Per advert", f"[dim]{average:.1f} s average, {max(app.durations):.1f} s max[/]")

    profitable = [p for p in app.plans if p.is_profitable]
    if profitable:
        summary.add_row("[bold]Total cost", f"{sum(p.cost for p in profitable):.2f} €")
        summary.add_row("[bold]Total profit", f"[bold green]{sum(p.profit for p in profitable):.2f} €[/]")

    for name, cached in (("Mother cache", adonis.mother_detail), ("Granny cache", adonis.grandmother_detail)):
        info = cached.cache_info()
        lookups = info.hits + info.misses
        rate = f" ({info.hits / lookups:.0%} hits)" if lookups else ""
        summary.add_row(f"[dim]{name}", f"[dim]{info.hits} hits, {info.misses} misses, {info.currsize} cached{rate}[/]")

    console.print(summary)

    path = write_book_report(f"report_{datetime.now():%Y%m%d_%H%M%S}.xlsx", app.plans)
    if path:
        console.print(f"[bold green]Report:[/] [link=file://{Path(path).resolve()}]{path}[/link]")
    else:
        console.print("[yellow]No profitable adverts, no report.[/]")


async def main():
    app = App(Store.load())
    console.rule("[bold cyan]Bookbot")
    console.print(f"[dim]{len(app.store)} adverts already seen[/]")

    """prejst iba tieto url adresy"""
    URLS = []

    async with aiohttp.ClientSession(
        headers={"User-Agent": USER_AGENT},
        timeout=aiohttp.ClientTimeout(total=10),
    ) as session:
        bazos = BazosClient(session)
        adonis = AdonisClient(session)
        claude = ClaudeClient(session, CatalogServer(adonis))

        """tuto sa da lepsie specifikovat inzeraty, ktore sa maju prechadzat"""
        advert_generator = bazos.query()

        send, receive = anyio.create_memory_object_stream[BazosAdvert](WORKERS * 2)

        try:
            async with anyio.create_task_group() as group:
                if URLS:
                    group.start_soon(adverts_from_urls, send.clone(), bazos, URLS, app)

                else:
                    group.start_soon(find_adverts, send.clone(), bazos, advert_generator, app)

                for _ in range(WORKERS):
                    group.start_soon(worker, receive.clone(), claude, adonis, app)

                # leave open only the clones
                receive.close()
                send.close()

        finally:
            app.store.save()
            print_summary(adonis, app)


if __name__ == "__main__":
    try:
        anyio.run(main)
    except KeyboardInterrupt:
        console.print("Cancelled by user.")
