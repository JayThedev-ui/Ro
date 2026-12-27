import os


def env_int(name: str, default: int = 0) -> int:
    value = os.getenv(name, "")
    try:
        return int(value) if value else default
    except (TypeError, ValueError):
        return default


DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# The Discord server assigned to this bot.
GUILD_ID = env_int("GUILD_ID")

# Persistent database file.
DB_PATH = os.getenv("DB_PATH", "rosearch.db")

SCAN_INTERVAL_MINUTES = max(1, env_int("SCAN_INTERVAL_MINUTES", 2))
CCU_TRACK_INTERVAL_MINUTES = max(1, env_int("CCU_TRACK_INTERVAL_MINUTES", 30))
MAX_POSTS_PER_SCAN = max(1, env_int("MAX_POSTS_PER_SCAN", 1))
