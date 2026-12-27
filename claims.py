import io
import random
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
from config import (
    DISCORD_TOKEN,
    GUILD_ID,
    SCAN_INTERVAL_MINUTES,
    CCU_TRACK_INTERVAL_MINUTES,
    MAX_POSTS_PER_SCAN
)


SEARCH_KEYWORDS = [
    "simulator", "tycoon", "obby", "rng", "anime",
    "tower defense", "horror", "survival", "fighting",
    "battlegrounds", "pet", "steal", "roleplay", "strategy"
]


def lead_score(
    ccu: int,
    visits: int,
    ratio: float,
    favorites: int
) -> tuple[int, int, int]:
    score = 45
    score += 25 if ccu >= 500 else 18 if ccu >= 150 else 12 if ccu >= 50 else 6
    score += 18 if ratio >= 85 else 12 if ratio >= 72 else 6 if ratio >= 60 else 0
    score += 7 if visits >= 100_000 else 4 if visits >= 20_000 else 0
    score += 5 if favorites >= 500 else 0

    score = min(score, 99)
    reward = max(10, round(score * 0.45))
    surge = min(85, max(12, int((score - 40) * 0.8)))

    return score, reward, surge


def build_forecast_chart(
    history: list[tuple],
    universe_id: int,
    current_ccu: int
) -> discord.File:
    now = datetime.now(timezone.utc)
    history = history[-5:]

    if len(history) >= 2:
        dates = [
            datetime.fromtimestamp(ts, timezone.utc).strftime("%m-%d")
            for ts, _ in history
        ]
        values = [int(ccu) for _, ccu in history]
    else:
        dates = [
            (now - timedelta(days=i)).strftime("%m-%d")
            for i in range(4, 0, -1)
        ] + ["Now"]

        base = max(5, int(current_ccu * 0.12))
        values = [
            base,
            int(base * 1.4),
            int(current_ccu * 0.35),
            int(current_ccu * 0.6),
            current_ccu
        ]

    future_dates = [
        (now + timedelta(days=i)).strftime("%m-%d")
        for i in range(1, 8)
    ]

    labels = dates + future_dates
    x_hist = list(range(len(dates)))
    x_future = list(range(len(dates) - 1, len(labels)))

    upper = [values[-1]] + [
        int(current_ccu * (1 + 0.25 * i))
        for i in range(1, 8)
    ]
    lower = [values[-1]] + [
        max(1, int(current_ccu * (0.5 + 0.02 * i)))
        for i in range(1, 8)
    ]

    fig, ax = plt.subplots(figsize=(7, 2.7), dpi=120)
    fig.patch.set_facecolor("#2b2d31")
    ax.set_facecolor("#2b2d31")

    ax.plot(x_hist, values, linewidth=2.2)
    ax.fill_between(x_hist, values, alpha=0.2)
    ax.fill_between(x_future, lower, upper, alpha=0.18)
    ax.plot(x_future, lower, linestyle="--", linewidth=1)

    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, color="#b5bac1", fontsize=7)
    ax.tick_params(axis="y", colors="#b5bac1", labelsize=7)

    ax.set_title(
        f"CCU history + illustrative 7-day range • Universe {universe_id}",
        color="white",
        fontsize=8
    )
    ax.grid(axis="y", alpha=0.15)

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

        super().__init__(
            command_prefix="!",
            intents=intents
        )

    async def setup_hook(self):
        await db.init_db()

        for extension in (
            "claims",
            "deals",
            "assistant",
            "exam"
        ):
            await self.load_extension(extension)

        await self.tree.sync()

        self.auto_scanner.change_interval(
            minutes=SCAN_INTERVAL_MINUTES
        )
        self.ccu_tracker.change_interval(
            minutes=CCU_TRACK_INTERVAL_MINUTES
        )

        self.auto_scanner.start()
        self.ccu_tracker.start()

    async def get_feature_channel(self, feature: str):
        """
        Gets a channel assigned to a feature for this bot's own server.
        The dashboard will eventually manage these assignments.
        """
        if not GUILD_ID:
            print("[Channel Routing] GUILD_ID is missing.")
            return None

        channel_id = await db.get_channel_assignment(
            feature,
            GUILD_ID
        )

        if not channel_id:
            print(f"[Channel Routing] No channel assigned to {feature}.")
            return None

        channel = self.get_channel(channel_id)

        if channel is None:
            try:
                channel = await self.fetch_channel(channel_id)
            except (
                discord.NotFound,
                discord.Forbidden,
                discord.HTTPException
            ):
                print(
                    f"[Channel Routing] Cannot access channel {channel_id}."
                )
                return None

        if not isinstance(
            channel,
            (discord.TextChannel, discord.Thread)
        ):
            return None

        if channel.guild.id != GUILD_ID:
            print("[Channel Routing] Rejected a channel from another server.")
            return None

        return channel

    async def post_lead(
        self,
        session,
        game,
        votes,
        channel
    ):
        uid = int(game["id"])
        ccu = int(game.get("playing") or 0)
        visits = int(game.get("visits") or 0)
        favorites = int(game.get("favoritedCount") or 0)
        ratio = float(votes.get("ratio") or 0)

        score, reward, surge = lead_score(
            ccu,
            visits,
            ratio,
            favorites
        )

        invite = await rbx.deep_find_discord(session, game)
        icon = await rbx.fetch_game_icon(session, uid)

        creator = game.get("creator") or {}
        place_id = game.get("rootPlaceId")

        game_url = (
            f"https://www.roblox.com/games/{place_id}"
            if place_id
            else f"https://www.roblox.com/games?universeId={uid}"
        )

        monitor_url = (
            f"https://romonitorstats.com/experience/{place_id}/"
            if place_id
            else "https://romonitorstats.com/"
        )

        embed = discord.Embed(
            title=game.get("name", "Unknown Roblox Game"),
            url=game_url,
            description=(
                f"✨ **New Game Discovery**\n"
                f"**Lead Score:** {score}/100 • "
                f"**Outreach Reward:** {reward} SP\n"
                f"**Universe ID:** {uid}\n\n"
                f"📊 **Current Stats**\n"
                f"Players Online: **{ccu:,}**\n"
                f"Total Visits: **{visits:,}**\n"
                f"Favorites: **{favorites:,}**\n"
                f"Like Ratio: **{ratio}%** "
                f"({votes.get('up', 0):,} up / "
                f"{votes.get('down', 0):,} down)\n\n"
                f"🚀 **Surge Signal:** {surge}% heuristic score; "
                f"not a guarantee of future growth.\n\n"
                f"🔗 **Discord:** {invite or 'Not found'}\n"
                f"📈 **RoMonitor:** {monitor_url}\n\n"
                f"**Creator:** {creator.get('name', 'Unknown')}\n"
                f"**Created:** {str(game.get('created', 'Unknown'))[:10]}\n"
                f"**Updated:** {str(game.get('updated', 'Unknown'))[:10]}"
            ),
            color=discord.Color.green(),
            timestamp=datetime.now(timezone.utc)
        )

        if icon:
            embed.set_thumbnail(url=icon)

        chart = build_forecast_chart([], uid, ccu)
        embed.set_image(url="attachment://rosearch_forecast.png")

        message = await channel.send(
            embed=embed,
            file=chart,
            view=PersistentClaimView()
        )

        thread_id = None

        try:
            thread = await message.create_thread(
                name=f"{game.get('name', 'Game')[:75]} • Outreach"
            )
            thread_id = thread.id

            await thread.send(
                "Use the Claim button to reserve this lead for two hours "
                "and submit outreach proof by DM."
            )
        except discord.HTTPException:
            pass

        await db.save_new_game({
            "universe_id": uid,
            "place_id": place_id,
            "name": game.get("name", "Unknown"),
            "creator_id": creator.get("id"),
            "creator_type": creator.get("type"),
            "creator_name": creator.get("name"),
            "discord_invite": invite,
            "playing": ccu,
            "visits": visits,
            "channel_id": channel.id,
            "message_id": message.id,
            "thread_id": thread_id
        }, sp_value=reward)

    async def run_scan_pass(
        self,
        max_posts: int = MAX_POSTS_PER_SCAN
    ):
        if not GUILD_ID:
            return "GUILD_ID is missing from the hosting environment."

        channel = await self.get_feature_channel("game_discoveries")

        if not channel:
            return (
                "No Game Discoveries channel is assigned. "
                "Assign one in the dashboard first."
            )

        keyword = random.choice(SEARCH_KEYWORDS)
        timeout = aiohttp.ClientTimeout(total=30)

        async with aiohttp.ClientSession(timeout=timeout) as session:
            ids = await rbx.search_games_by_keyword(
                session,
                keyword,
                50
            )

            fresh = []

            for uid in ids:
                if not await db.game_exists(uid):
                    fresh.append(uid)

            if not fresh:
                return (
                    f"Scanned **{keyword}**; no new games found "
                    f"among {len(ids)} results."
                )

            random.shuffle(fresh)

            details = await rbx.fetch_batch_game_details(
                session,
                fresh[:50]
            )

            votes = await rbx.fetch_batch_votes(
                session,
                [game["id"] for game in details]
            )

            posted = 0

            for game in details:
                if posted >= max_posts:
                    break

                ccu = int(game.get("playing") or 0)
                visits = int(game.get("visits") or 0)

                vote = votes.get(
                    int(game["id"]),
                    {"ratio": 0, "up": 0, "down": 0}
                )

                if ccu < 15 or visits < 5000 or vote["ratio"] < 55:
                    continue

                try:
                    await self.post_lead(
                        session,
                        game,
                        vote,
                        channel
                    )
                    posted += 1
                except discord.HTTPException as exc:
                    print(f"[Post Error] {exc}")

            return (
                f"Scan complete for **{keyword}** — "
                f"posted {posted} new lead(s)."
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
                games = await rbx.fetch_batch_game_details(
                    session,
                    ids
                )

                for game in games:
                    await db.log_ccu_snapshot(
                        int(game["id"]),
                        int(game.get("playing") or 0),
                        int(game.get("visits") or 0)
                    )

        except Exception as exc:
            print(f"[CCU Tracker Error] {type(exc).__name__}: {exc}")

    @ccu_tracker.before_loop
    async def before_ccu_tracker(self):
        await self.wait_until_ready()


bot = RoSearchBot()


@bot.tree.command(
    name="forcescan",
    description="Run a discovery scan immediately"
)
async def forcescan(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)

    try:
        result = await bot.run_scan_pass()
        await interaction.followup.send(
            result,
            ephemeral=True
        )
    except Exception as exc:
        await interaction.followup.send(
            f"Scan failed: {type(exc).__name__}: {exc}",
            ephemeral=True
        )


@bot.tree.command(
    name="graph",
    description="Show tracked CCU history and an illustrative forecast"
)
@app_commands.describe(universe_id="Roblox Universe ID")
async def graph(
    interaction: discord.Interaction,
    universe_id: int
):
    await interaction.response.defer()

    history = await db.get_ccu_history(universe_id)
    game = await db.get_game(universe_id)

    if not game:
        return await interaction.followup.send(
            "That Universe ID is not being tracked."
        )

    file = build_forecast_chart(
        history,
        universe_id,
        int(game.get("last_ccu") or 0)
    )

    await interaction.followup.send(file=file)


@bot.event
async def on_ready():
    print(f"RoSearch connected as {bot.user} ({bot.user.id})")
    print(f"Assigned server ID: {GUILD_ID}")


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN is missing. Add it to your hosting environment variables."
        )

    if not GUILD_ID:
        raise RuntimeError(
            "GUILD_ID is missing. Add the RoSearch Discord server ID to your hosting environment variables."
        )

    bot.run(DISCORD_TOKEN)
