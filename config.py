import os

def env_int(name: str, default: int = 0) -> int:
    value = os.getenv(name, "")
    try:
        return int(value) if value else default
    except ValueError:
        return default

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

NORMAL_CHANNEL_ID = env_int("NORMAL_CHANNEL_ID")
TINY_CHANNEL_ID = env_int("TINY_CHANNEL_ID")
PRIORITY_CHANNEL_ID = env_int("PRIORITY_CHANNEL_ID")
GC_REVIEW_CHANNEL_ID = env_int("GC_REVIEW_CHANNEL_ID")
TALENT_APPLICATION_CHANNEL_ID = env_int("TALENT_APPLICATION_CHANNEL_ID")
DISCOVERY_GUILD_ID = env_int("DISCOVERY_GUILD_ID", 1585857401406623777)
DISCOVERY_CATEGORY_NAME = os.getenv("DISCOVERY_CATEGORY_NAME", "---Gamebot---")
TALENTHUB_GUILD_ID = 1556737624956211280
MAIN_SERVER_GUILD_ID = 1585857401406623777
DEV_SERVER_GUILD_ID = 1586097007116943423
COMMUNITY_MEMBER_ROLE_NAME = "Community Member"
TICKET_CATEGORY_NAME = "Tickets"
TALENT_SKILL_ROLE_NAMES = (
    "ROBLOX AI Developers",
    "Scripters",
    "SFX",
    "VFX",
    "UI",
    "Anims",
)

DB_PATH = os.getenv("DB_PATH", "rosearch.db")
SCAN_INTERVAL_MINUTES = env_int("SCAN_INTERVAL_MINUTES", 2)
CCU_TRACK_INTERVAL_MINUTES = env_int("CCU_TRACK_INTERVAL_MINUTES", 30)
MAX_POSTS_PER_SCAN = env_int("MAX_POSTS_PER_SCAN", 1)
