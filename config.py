import os

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

if load_dotenv:
    load_dotenv()


def _parse_ids(value: str) -> set[int]:
    ids: set[int] = set()
    for raw_id in value.replace(" ", "").split(","):
        if raw_id:
            ids.add(int(raw_id))
    return ids


TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
ADMIN_IDS = _parse_ids(os.getenv("ADMIN_IDS", ""))
DATABASE_PATH = os.getenv("DATABASE_PATH", "jeopardy.db")
DEV_GUILD_ID = os.getenv("DEV_GUILD_ID", "").strip()
