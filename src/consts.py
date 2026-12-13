from rich.console import Console

console = Console()

BOOKBOT_SERVER = "https://bookbot.sk/"
BOOKBOT_EMAIL = "info@bookbot.sk"

STORE_FILE = "store.json"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36 Edg/154.0.0.0"
MIN_PROFIT = 18  # € per advert, worst case: below this the advert isn't worth the trip
MIN_GROUP_PROFIT = 3  # € per price group, worst case: cheaper groups aren't bought
MIN_ESTIMATED_COUNT_TO_TAKE = 90
