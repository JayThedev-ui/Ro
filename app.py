import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import database as db
import roblox_api as rbx
from claims import PersistentClaimView
from tickets import ensure_ticket_category
from config import (
    DISCORD_TOKEN, NORMAL_CHANNEL_ID, TINY_CHANNEL_ID, PRIORITY_CHANNEL_ID,
    DISCOVERY_GUILD_ID, DISCOVERY_CATEGORY_NAME,
    SCAN_INTERVAL_MINUTES, CCU_TRACK_INTERVAL_MINUTES, MAX_POSTS_PER_SCAN,
    TALENTHUB_GUILD_ID, MAIN_SERVER_GUILD_ID, DEV_SERVER_GUILD_ID,
    COMMUNITY_MEMBER_ROLE_NAME, TALENT_SKILL_ROLE_NAMES,
)

LOGGER = logging.getLogger(__name__)

CHANNEL_DISPLAY_NAMES = {
    "guide": "📘・guide",
    "games": "🎮・games",
    "new-games": "🆕・new-games",
    "rising-games": "📈・rising-games",
    "staff-reports": "🛡️・staff-reports",
}

def lead_score(ccu: int, visits: int, ratio: float, favorites: int) -> tuple[int, int, int]:
    score = 45
    score += 25 if ccu >= 500 else 18 if ccu >= 150 else 12 if ccu >= 50 else 6
    score += 18 if ratio >= 85 else 12 if ratio >= 72 else 6 if ratio >= 60 else 0
    score += 7 if visits >= 100_000 else 4 if visits >= 20_000 else 0
    score += 5 if favorites >= 500 else 0
    score = min(score, 99)
    return score, max(10, round(score * 0.45)), min(85, max(12, int((score - 40) * 0.8)))

def channel_key_for_ccu(ccu: int) -> str:
    if ccu >= 3000:
        return "priority"
    if ccu < 1000:
        return "tiny"
    return "normal"

def build_forecast_chart(history: list[tuple], universe_id: int, current_ccu: int) -> discord.File:
    now = datetime.now(timezone.utc)
    history = history[-5:]
    if len(history) >= 2:
        dates = [datetime.fromtimestamp(ts, timezone.utc).strftime("%m-%d") for ts, _ in history]
        values = [int(ccu) for _, ccu in history]
    else:
        dates = [(now - timedelta(days=i)).strftime("%m-%d") for i in range(4, 0, -1)] + ["Now"]
        base = max(5, int(current_ccu * 0.12))
        values = [base, int(base * 1.4), int(current_ccu * .35), int(current_ccu * .6), current_ccu]
    future_dates = [(now + timedelta(days=i)).strftime("%m-%d") for i in range(1, 8)]
    labels = dates + future_dates
    x_hist = list(range(len(dates)))
    x_future = list(range(len(dates) - 1, len(labels)))
    upper = [values[-1]] + [int(current_ccu * (1 + .25 * i)) for i in range(1, 8)]
    lower = [values[-1]] + [max(1, int(current_ccu * (.5 + .02 * i))) for i in range(1, 8)]
    fig, ax = plt.subplots(figsize=(7, 2.7), dpi=120)
    fig.patch.set_facecolor("#2b2d31")
    ax.set_facecolor("#2b2d31")
    ax.plot(x_hist, values, linewidth=2.2)
    ax.fill_between(x_hist, values, alpha=.2)
    ax.fill_between(x_future, lower, upper, alpha=.18)
    ax.plot(x_future, lower, linestyle="--", linewidth=1)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, color="#b5bac1", fontsize=7)
    ax.tick_params(axis="y", colors="#b5bac1", labelsize=7)
    ax.set_title(f"CCU history + illustrative 7-day range • Universe {universe_id}", color="white", fontsize=8)
    ax.grid(axis="y", alpha=.15)
    for spine in ax.spines.values():
        spine.set_visible(False)
    plt.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buffer.seek(0)
    return discord.File(buffer, filename="rosearch_forecast.png")

class RoSearchBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)
        self.discovery_channels: dict[str, int] = {}
        self._discovery_setup_lock = asyncio.Lock()
        self._discovery_channels_ready = False
        self._role_cleanup_complete: set[int] = set()

    async def setup_hook(self):
        await db.init_db()
        for extension in ("claims", "deals", "assistant", "talent", "tickets", "program"):
            await self.load_extension(extension)
        await self.tree.sync()
        self.auto_scanner.start()
        self.ccu_tracker.start()

    async def ensure_discovery_channels(self) -> str | None:
        if self._discovery_channels_ready:
            return None

        async with self._discovery_setup_lock:
            if self._discovery_channels_ready:
                return None

            guild = self.get_guild(DISCOVERY_GUILD_ID)
            if not guild:
                return f"Discovery server {DISCOVERY_GUILD_ID} is unavailable; invite the bot to that server."

            category = discord.utils.get(guild.categories, name=DISCOVERY_CATEGORY_NAME)
            if not category:
                category = await guild.create_category(DISCOVERY_CATEGORY_NAME)

            for channel in category.text_channels:
                renamed = CHANNEL_DISPLAY_NAMES.get(channel.name)
                if renamed and "ticket" not in channel.name.casefold():
                    await channel.edit(name=renamed)

            definitions = {
                "normal": (
                    "🔹・normal-games",
                    "High-priority acquisition prospects with 1,000–2,999 concurrent players.",
                    NORMAL_CHANNEL_ID,
                    ("rosearch-normal",),
                ),
                "tiny": (
                    "🎮・tiny-games",
                    "Consideration prospects with 250–999 concurrent players; exceptional analytics required.",
                    TINY_CHANNEL_ID,
                    ("rosearch-tiny",),
                ),
                "priority": (
                    "⭐・priority-games",
                    "Very high and major acquisition prospects with 3,000+ concurrent players.",
                    PRIORITY_CHANNEL_ID,
                    ("rosearch-priority",),
                ),
            }

            channel_names = {}
            for key, (name, topic, configured_id, legacy_names) in definitions.items():
                channel = guild.get_channel(configured_id) if configured_id else None
                if channel and "ticket" in channel.name.casefold():
                    channel = None
                if not isinstance(channel, discord.TextChannel):
                    channel = discord.utils.get(category.text_channels, name=name)
                if not channel:
                    channel = discord.utils.get(guild.text_channels, name=name)
                if not channel:
                    for legacy_name in legacy_names:
                        channel = discord.utils.get(guild.text_channels, name=legacy_name)
                        if channel:
                            break
                if not channel:
                    channel = await guild.create_text_channel(
                        name,
                        category=category,
                        topic=topic,
                    )
                else:
                    changes = {}
                    if channel.name != name:
                        changes["name"] = name
                    if channel.category_id != category.id:
                        changes.update(category=category, sync_permissions=True)
                    if channel.topic != topic:
                        changes["topic"] = topic
                    if changes:
                        await channel.edit(**changes)
                self.discovery_channels[key] = channel.id
                channel_names[key] = channel.name

            self._discovery_channels_ready = True
            print(
                "[Channels] Discovery channels ready: "
                + ", ".join(
                    f"{key}=#{name}" for key, name in channel_names.items()
                )
            )
            return None

    def pick_channel(self, ccu: int):
        key = channel_key_for_ccu(ccu)
        configured_id = {
            "normal": NORMAL_CHANNEL_ID,
            "tiny": TINY_CHANNEL_ID,
            "priority": PRIORITY_CHANNEL_ID,
        }[key]
        channel_id = self.discovery_channels.get(key) or configured_id
        channel = self.get_channel(channel_id) if channel_id else None
        return channel if isinstance(channel, (discord.TextChannel, discord.Thread)) else None

    async def post_lead(self, session, game, votes, channel):
        uid = int(game["id"])
        ccu = int(game.get("playing") or 0)
        visits = int(game.get("visits") or 0)
        favorites = int(game.get("favoritedCount") or 0)
        ratio = float(votes.get("ratio") or 0)
        score, reward, surge = lead_score(ccu, visits, ratio, favorites)
        invite = await rbx.deep_find_discord(session, game)
        icon = await rbx.fetch_game_icon(session, uid)
        creator = game.get("creator") or {}
        place_id = game.get("rootPlaceId")
        acquisition_priority = (
            "Major acquisition opportunity"
            if ccu >= 5000 else
            "Very high priority"
            if ccu >= 3000 else
            "High priority"
            if ccu >= 1000 else
            "Consider only if analytics are exceptional"
        )
        game_url = f"https://www.roblox.com/games/{place_id}" if place_id else f"https://www.roblox.com/games?universeId={uid}"
        monitor_url = f"https://romonitorstats.com/experience/{place_id}/" if place_id else "https://romonitorstats.com/"
        embed = discord.Embed(
            title=game.get("name", "Unknown Roblox Game"),
            url=game_url,
            description=(
                f"📈 **Rising Discovery!**\n"
                f"**Score:** {score}/100 • **Verified Outreach Reward:** {reward} SP\n"
                f"📅 **Created:** {str(game.get('created', 'Unknown'))[:10]}\n"
                f"🎯 **Universe ID:** `{uid}`\n\n"
                f"**Acquisition tier:** {acquisition_priority}\n"
                f"🔮 **Surge Signal:** {surge}% heuristic score; not a guarantee of growth."
            ),
            color=discord.Color.green(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.add_field(
            name="🎮 Game Signals",
            value=(
                f"Acquisition tier: **{acquisition_priority}**\n"
                f"Under 250K visits: **{'Yes' if visits < 250_000 else 'No'}**\n"
                f"CCU: **{ccu:,}**\n"
                f"Surge signal: **{surge}%** (heuristic, not a probability)"
            ),
            inline=True,
        )
        embed.add_field(
            name="📊 Engagement",
            value=(
                f"Players Online: **{ccu:,}**\n"
                f"Total Visits: **{visits:,}**\n"
                f"Favorites: **{favorites:,}**\n"
                f"Rating: **{ratio}%**\n"
                f"Likes: **{votes.get('up', 0):,}** | Dislikes: **{votes.get('down', 0):,}**"
            ),
            inline=True,
        )
        embed.add_field(
            name="🔗 Links",
            value=(
                f"**Roblox:** [Open Experience]({game_url})\n"
                f"**Discord:** {invite}\n"
                f"**RoMonitor:** [View Stats]({monitor_url})"
            ),
            inline=False,
        )
        embed.add_field(
            name="📋 Analytics to Request",
            value=(
                "Day 1/7/30 retention, QPTR, average session duration, revenue and monetization, "
                "recent CCU trends, player acquisition sources, and update potential. "
                "Attach owner-provided screenshots in the acquisition ticket."
            ),
            inline=False,
        )
        embed.add_field(
            name="Metadata",
            value=(
                f"Genre: **{game.get('genre') or 'Unknown'}**\n"
                f"Creator: **{creator.get('name', 'Unknown')}**\n"
                f"Updated: **{str(game.get('updated', 'Unknown'))[:10]}**"
            ),
            inline=False,
        )
        if icon:
            embed.set_thumbnail(url=icon)
        chart = build_forecast_chart([], uid, ccu)
        embed.set_image(url="attachment://rosearch_forecast.png")
        message = await channel.send(embed=embed, file=chart, view=PersistentClaimView())
        thread_id = None
        try:
            thread = await message.create_thread(name=f"{game.get('name', 'Game')[:75]} • Outreach")
            thread_id = thread.id
            await thread.send("Use the Claim button to reserve this lead for two hours and submit outreach proof by DM.")
        except discord.HTTPException:
            pass
        await db.save_new_game({
            "universe_id": uid, "place_id": place_id, "name": game.get("name", "Unknown"),
            "creator_id": creator.get("id"), "creator_type": creator.get("type"),
            "creator_name": creator.get("name"), "discord_invite": invite,
            "playing": ccu, "visits": visits, "channel_id": channel.id,
            "message_id": message.id, "thread_id": thread_id
        }, sp_value=reward)

    async def run_scan_pass(self, max_posts: int = MAX_POSTS_PER_SCAN):
        setup_error = await self.ensure_discovery_channels()
        if setup_error:
            return setup_error
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            posted = {"tiny": 0, "normal": 0, "priority": 0}
            found = {"tiny": 0, "normal": 0, "priority": 0}
            romonitor_games = await rbx.fetch_romonitor_featured_games(session)
            place_to_universe = await rbx.resolve_place_ids_to_universes(
                session,
                [int(game["placeId"]) for game in romonitor_games],
            )
            universe_to_place = {
                universe_id: place_id
                for place_id, universe_id in place_to_universe.items()
            }
            universe_to_monitor_game = {
                place_to_universe[int(game["placeId"])]: game
                for game in romonitor_games
                if int(game["placeId"]) in place_to_universe
            }
            candidate_ids = set(universe_to_place)

            existing_ids = await db.existing_game_ids(list(candidate_ids))
            fresh = list(candidate_ids - existing_ids)
            details = await rbx.fetch_batch_game_details(session, fresh)
            votes = await rbx.fetch_batch_votes(session, [game["id"] for game in details])
            for game in details:
                universe_id = int(game["id"])
                monitor_game = universe_to_monitor_game.get(universe_id, {})
                game["rootPlaceId"] = (
                    game.get("rootPlaceId")
                    or universe_to_place.get(universe_id)
                )
                game["name"] = game.get("name") or monitor_game.get("name")
                game["playing"] = game.get("playing") or monitor_game.get("playing")
                ccu = int(game.get("playing") or 0)
                visits = int(game.get("visits") or 0)
                vote = votes.get(universe_id)
                if vote is None:
                    try:
                        rating = float(monitor_game.get("rating") or 0)
                    except (TypeError, ValueError):
                        rating = 0
                    vote = {"ratio": rating, "up": 0, "down": 0}
                if ccu < 250 or visits < 5000 or vote["ratio"] < 55:
                    continue

                channel_key = channel_key_for_ccu(ccu)
                if posted[channel_key] >= max_posts:
                    continue
                found[channel_key] += 1
                channel = self.pick_channel(ccu)
                if not channel:
                    continue
                try:
                    await self.post_lead(session, game, vote, channel)
                    posted[channel_key] += 1
                except discord.HTTPException as exc:
                    print(f"[Post Error] {exc}")

            counts = ", ".join(
                f"{key} games: "
                f"{posted[key]} posted / {found[key]} eligible"
                for key in ("tiny", "normal", "priority")
            )
            return (
                f"Scanned RoMonitor featured games: {len(romonitor_games)} entries, "
                f"{len(place_to_universe)} places resolved. "
                f"Candidates: {len(candidate_ids)}, new: {len(fresh)}, "
                f"details: {len(details)}. {counts}."
            )

    @tasks.loop(minutes=2)
    async def auto_scanner(self):
        try:
            result = await self.run_scan_pass()
            print(f"[Scanner] {result}")
        except Exception as exc:
            print(f"[Scanner Error] {type(exc).__name__}: {exc}")

    @auto_scanner.before_loop
    async def before_auto_scanner(self):
        await self.wait_until_ready()

    @tasks.loop(minutes=30)
    async def ccu_tracker(self):
        try:
            ids = await db.get_tracked_universes()
            if not ids:
                return
            async with aiohttp.ClientSession() as session:
                games = await rbx.fetch_batch_game_details(session, ids)
                for game in games:
                    await db.log_ccu_snapshot(int(game["id"]), int(game.get("playing") or 0), int(game.get("visits") or 0))
        except Exception as exc:
            print(f"[CCU Tracker Error] {type(exc).__name__}: {exc}")

    @ccu_tracker.before_loop
    async def before_ccu_tracker(self):
        await self.wait_until_ready()

bot = RoSearchBot()

async def remove_talent_skill_roles(guild: discord.Guild) -> bool:
    if guild.id == DEV_SERVER_GUILD_ID:
        return True
    if guild.id not in (TALENTHUB_GUILD_ID, MAIN_SERVER_GUILD_ID):
        LOGGER.error("Refusing to remove talent roles from unconfigured guild %s", guild.id)
        return False
    failed = False
    talent_role_names = {name.casefold() for name in TALENT_SKILL_ROLE_NAMES}
    for role in list(guild.roles):
        if role.name.casefold() not in talent_role_names:
            continue
        if not role.is_assignable():
            LOGGER.error(
                "Cannot remove talent role %r from guild %s: role is managed or above the bot",
                role.name,
                guild.id,
            )
            failed = True
            continue
        try:
            await role.delete(reason="Talent skill roles are reserved for the dev server")
        except discord.HTTPException:
            LOGGER.exception(
                "Failed to remove talent role %r from guild %s",
                role.name,
                guild.id,
            )
            failed = True
        else:
            LOGGER.info("Removed talent role %r from guild %s", role.name, guild.id)
    return not failed

async def assign_talenthub_member_role(member: discord.Member) -> None:
    if member.guild.id != TALENTHUB_GUILD_ID:
        return
    role = discord.utils.get(member.guild.roles, name=COMMUNITY_MEMBER_ROLE_NAME)
    if role is None:
        LOGGER.error(
            "Cannot assign %r to new Talenthub member %s: role does not exist in guild %s",
            COMMUNITY_MEMBER_ROLE_NAME,
            member.id,
            member.guild.id,
        )
        return
    if not role.is_assignable():
        LOGGER.error(
            "Cannot assign %r to new Talenthub member %s: role is managed or above the bot",
            COMMUNITY_MEMBER_ROLE_NAME,
            member.id,
        )
        return
    try:
        await member.add_roles(
            role,
            reason="Automatically assign the Community Member role to Talenthub joiners",
        )
    except discord.HTTPException:
        LOGGER.exception(
            "Failed to assign %r to new Talenthub member %s",
            COMMUNITY_MEMBER_ROLE_NAME,
            member.id,
        )

@bot.event
async def on_member_join(member: discord.Member):
    await assign_talenthub_member_role(member)

@bot.tree.command(name="forcescan", description="Run a discovery scan immediately")
async def forcescan(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        await interaction.followup.send(await bot.run_scan_pass(), ephemeral=True)
    except Exception as exc:
        await interaction.followup.send(f"Scan failed: {type(exc).__name__}: {exc}", ephemeral=True)

@bot.tree.command(name="graph", description="Show tracked CCU history and an illustrative forecast")
@app_commands.describe(universe_id="Roblox Universe ID")
async def graph(interaction: discord.Interaction, universe_id: int):
    await interaction.response.defer()
    history = await db.get_ccu_history(universe_id)
    game = await db.get_game(universe_id)
    if not game:
        return await interaction.followup.send("That Universe ID is not being tracked.")
    file = build_forecast_chart(history, universe_id, int(game.get("last_ccu") or 0))
    await interaction.followup.send(file=file)

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    LOGGER.error(
        "Application command failed: %s",
        error,
        exc_info=(type(error), error, error.__traceback__),
    )
    message = "That command failed or is no longer available. Try again or contact staff."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)

@bot.event
async def on_ready():
    print(f"RoSearch connected as {bot.user} ({bot.user.id})")
    main_guild = bot.get_guild(MAIN_SERVER_GUILD_ID)
    if main_guild is None:
        LOGGER.error("Cannot ensure the Tickets category: main server %s is unavailable", MAIN_SERVER_GUILD_ID)
    else:
        try:
            await ensure_ticket_category(main_guild)
        except discord.HTTPException:
            LOGGER.exception("Failed to ensure the Tickets category in main server %s", MAIN_SERVER_GUILD_ID)

    for guild_id in (TALENTHUB_GUILD_ID, MAIN_SERVER_GUILD_ID):
        if guild_id in bot._role_cleanup_complete:
            continue
        if guild_id == DEV_SERVER_GUILD_ID:
            continue
        guild = bot.get_guild(guild_id)
        if guild is None:
            LOGGER.error("Cannot sync talent roles: guild %s is unavailable", guild_id)
            continue
        if await remove_talent_skill_roles(guild):
            bot._role_cleanup_complete.add(guild_id)

if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing. Add it to your hosting environment variables.")
    bot.run(DISCORD_TOKEN)
