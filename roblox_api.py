import asyncio
import re
import aiohttp

ROMONITOR_FEATURED_GAMES = "https://romonitorstats.com/api/v1/stats/featured-games/get/"
GAME_DETAILS = "https://games.roblox.com/v1/games"
VOTES_URL = "https://games.roblox.com/v1/games/votes"
ICON_URL = "https://thumbnails.roblox.com/v1/games/icons"
DISCORD_INVITE_RE = re.compile(
    r"https?://(?:www\.)?(?:discord\.gg|discord\.com/invite)/[A-Za-z0-9-]+",
    re.I,
)


def _headers():
    return {"User-Agent": "Mozilla/5.0 RoSearchBot/1.0", "Accept": "application/json"}


async def _json(session: aiohttp.ClientSession, url: str, **kwargs):
    try:
        async with session.get(url, headers=_headers(), timeout=aiohttp.ClientTimeout(total=20), **kwargs) as resp:
            if resp.status != 200:
                return {}
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return {}


async def fetch_romonitor_featured_games(
    session: aiohttp.ClientSession,
    limit: int = 50,
) -> list[dict]:
    async with session.get(
        ROMONITOR_FEATURED_GAMES,
        headers=_headers(),
        timeout=aiohttp.ClientTimeout(total=20),
    ) as response:
        if response.status != 200:
            raise RuntimeError(
                f"RoMonitor featured-games API returned HTTP {response.status}"
            )
        try:
            games = await response.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as exc:
            raise RuntimeError("RoMonitor featured-games API returned invalid JSON") from exc

    if not isinstance(games, list):
        raise RuntimeError("RoMonitor featured-games API returned an unexpected response")
    return [
        game for game in games[:limit]
        if (
            isinstance(game, dict)
            and str(game.get("placeId", "")).isdigit()
            and int(game["placeId"]) > 0
        )
    ]

async def resolve_place_ids_to_universes(
    session: aiohttp.ClientSession,
    place_ids: list[int],
) -> dict[int, int]:
    semaphore = asyncio.Semaphore(8)

    async def resolve(place_id: int) -> tuple[int, int] | None:
        async with semaphore:
            data = await _json(
                session,
                f"https://apis.roblox.com/universes/v1/places/{place_id}/universe",
            )
        universe_id = data.get("universeId")
        return (place_id, int(universe_id)) if universe_id else None

    resolved = await asyncio.gather(
        *(resolve(int(place_id)) for place_id in dict.fromkeys(place_ids))
    )
    return {
        place_id: universe_id
        for item in resolved
        if item is not None
        for place_id, universe_id in (item,)
    }


async def fetch_batch_game_details(session: aiohttp.ClientSession, universe_ids: list[int]) -> list[dict]:
    results = []
    clean = list(dict.fromkeys(int(x) for x in universe_ids if x))
    for start in range(0, len(clean), 50):
        chunk = clean[start:start + 50]
        if not chunk:
            continue
        data = await _json(session, f"{GAME_DETAILS}", params={"universeIds": ",".join(map(str, chunk))})
        results.extend(data.get("data", []))
    return results

async def fetch_batch_votes(session: aiohttp.ClientSession, universe_ids: list[int]) -> dict[int, dict]:
    result = {}
    clean = list(dict.fromkeys(int(x) for x in universe_ids if x))
    for start in range(0, len(clean), 100):
        chunk = clean[start:start + 100]
        data = await _json(session, VOTES_URL, params={"universeIds": ",".join(map(str, chunk))})
        for item in data.get("data", []):
            up = int(item.get("upVotes", 0) or 0)
            down = int(item.get("downVotes", 0) or 0)
            total = up + down
            result[int(item["id"])] = {"up": up, "down": down, "ratio": round(up * 100 / total, 1) if total else 0.0}
    return result

async def fetch_game_icon(session: aiohttp.ClientSession, universe_id: int) -> str | None:
    data = await _json(session, ICON_URL, params={"universeIds": universe_id, "size": "512x512", "format": "Png", "isCircular": "false"})
    items = data.get("data", [])
    return items[0].get("imageUrl") if items else None

async def deep_find_discord(session: aiohttp.ClientSession, game: dict) -> str:
    candidates = []
    universe_id = game.get("id")
    if universe_id:
        social = await _json(session, f"https://games.roblox.com/v1/games/{universe_id}/social-links")
        for item in social.get("data", []):
            url = item.get("url", "")
            match = DISCORD_INVITE_RE.search(url)
            if match:
                candidates.append(match.group(0))
    description = game.get("description") or ""
    candidates.extend(DISCORD_INVITE_RE.findall(description))
    return candidates[0] if candidates else "Not Linked"
