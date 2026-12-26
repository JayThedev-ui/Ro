import logging
import discord
from discord import app_commands
from discord.ext import commands
import database as db
from config import GC_REVIEW_CHANNEL_ID

LOGGER = logging.getLogger(__name__)

class GCReviewView(discord.ui.View):
    def __init__(self, request_id: int):
        super().__init__(timeout=None)
        self.request_id = request_id
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.custom_id = f"rosearch:gc:{request_id}:{'approve' if child.label == 'Approve GC (+100 SP)' else 'deny'}"

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        LOGGER.error(
            "Deal review interaction failed",
            exc_info=(type(error), error, error.__traceback__),
        )
        message = "That review action failed. Please try again or contact staff."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("You need Manage Server permission to review deals.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Approve GC (+100 SP)", style=discord.ButtonStyle.success)
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._resolve(interaction, "approved")

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._resolve(interaction, "denied")

    async def _resolve(self, interaction: discord.Interaction, status: str):
        await interaction.response.defer(ephemeral=True)
        changed = await db.resolve_gc_request(self.request_id, status, interaction.user.id)
        if not changed:
            return await interaction.followup.send("This request has already been reviewed.", ephemeral=True)
        for item in self.children:
            item.disabled = True
        await interaction.message.edit(view=self)
        await interaction.followup.send(f"Request #{self.request_id} {status}.", ephemeral=True)

class DealsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def restore_views(self):
        for request in await db.pending_gc_requests():
            self.bot.add_view(GCReviewView(request["id"]), message_id=request["review_message_id"])

    @app_commands.command(name="gcrequest", description="Submit a group-chat deal for staff review")
    @app_commands.describe(
        game_link="Roblox game link",
        owner_discord_id="Owner's Discord ID",
        asking_price="Owner-stated asking price, if provided; do not negotiate",
        notes="Extra deal details",
    )
    async def gcrequest(self, interaction: discord.Interaction, game_link: str, owner_discord_id: str, asking_price: str, notes: str = ""):
        if not game_link.startswith(("https://www.roblox.com/", "https://roblox.com/")):
            return await interaction.response.send_message("Please provide a valid Roblox game URL.", ephemeral=True)
        if not owner_discord_id.isdigit() or not (17 <= len(owner_discord_id) <= 20):
            return await interaction.response.send_message("Owner Discord ID must be 17–20 digits.", ephemeral=True)
        if not GC_REVIEW_CHANNEL_ID:
            return await interaction.response.send_message("GC review channel is not configured.", ephemeral=True)
        channel = self.bot.get_channel(GC_REVIEW_CHANNEL_ID)
        if not channel:
            return await interaction.response.send_message("I cannot access the configured GC review channel.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        req_id = await db.create_gc_request(interaction.user.id, game_link, owner_discord_id, asking_price, notes)
        embed = discord.Embed(title=f"Group Chat Deal Request #{req_id}", color=discord.Color.orange())
        embed.add_field(name="Submitted by", value=interaction.user.mention)
        embed.add_field(name="Game", value=game_link, inline=False)
        embed.add_field(name="Owner Discord ID", value=f"`{owner_discord_id}`")
        embed.add_field(name="Owner-stated Asking Price (not an offer)", value=asking_price)
        embed.add_field(name="Notes", value=notes or "None", inline=False)
        embed.add_field(
            name="Review boundary",
            value="This submission is not an offer. Scouts must not promise amounts or negotiate terms.",
            inline=False,
        )
        message = await channel.send(embed=embed, view=GCReviewView(req_id))
        await db.set_gc_review_message(req_id, message.id)
        await interaction.followup.send(f"Your deal request #{req_id} was submitted for review.", ephemeral=True)

    @app_commands.command(name="leaderboard", description="Show the top RoSearch scouts")
    async def leaderboard(self, interaction: discord.Interaction):
        await interaction.response.defer()
        rows = await db.get_leaderboard(10)
        if not rows:
            return await interaction.followup.send("No scout points have been earned yet.")
        lines = []
        for index, row in enumerate(rows, 1):
            lines.append(f"**{index}.** <@{row['discord_id']}> — **{row['points']} SP**")
        embed = discord.Embed(title="🏆 RoSearch Scout Leaderboard", description="\n".join(lines), color=discord.Color.gold())
        await interaction.followup.send(embed=embed)

async def setup(bot: commands.Bot):
    cog = DealsCog(bot)
    await bot.add_cog(cog)
    await cog.restore_views()
