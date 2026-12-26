import asyncio
import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

import database as db
from config import MAIN_SERVER_GUILD_ID, TICKET_CATEGORY_NAME


LOGGER = logging.getLogger(__name__)
TICKET_TOPIC_PREFIX = "rosearch-ticket-owner:"
TICKET_CATEGORY_LOCK = asyncio.Lock()
ROBLOX_GAME_URL_RE = re.compile(
    r"https?://(?:www\.)?roblox\.com/games/\d+(?:/[^\s]*)?",
    re.I,
)


async def ensure_ticket_category(guild: discord.Guild) -> discord.CategoryChannel:
    if guild.id != MAIN_SERVER_GUILD_ID:
        raise ValueError("The Tickets category can only be created in the main server.")
    async with TICKET_CATEGORY_LOCK:
        category = discord.utils.find(
            lambda item: item.name.casefold() == TICKET_CATEGORY_NAME.casefold(),
            guild.categories,
        )
        if category:
            return category
        return await guild.create_category(
            TICKET_CATEGORY_NAME,
            reason="Create the category for private acquisition tickets",
        )


async def archive_ticket_channel(
    channel: discord.TextChannel,
    owner_id: int,
    reason: str,
) -> None:
    closed_overwrites = dict(channel.overwrites)
    ticket_owner = channel.guild.get_member(owner_id)
    if ticket_owner is None:
        ticket_owner = next(
            (target for target in closed_overwrites if getattr(target, "id", None) == owner_id),
            None,
        )
    if ticket_owner:
        closed_overwrites[ticket_owner] = discord.PermissionOverwrite(
            view_channel=False,
            send_messages=False,
        )
    await channel.edit(
        name=f"closed-{channel.name}"[:100],
        topic=f"rosearch-ticket-closed-owner:{owner_id}",
        overwrites=closed_overwrites,
        reason=reason,
    )


async def report_ticket_error(
    interaction: discord.Interaction,
    error: Exception,
    context: str,
):
    LOGGER.error(
        "%s failed",
        context,
        exc_info=(type(error), error, error.__traceback__),
    )
    message = "That ticket action failed. Please try again or contact staff."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        await report_ticket_error(interaction, error, "Ticket close")

    @discord.ui.button(
        label="Close Ticket",
        style=discord.ButtonStyle.danger,
        emoji="🔒",
        custom_id="rosearch:ticket:close",
    )
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or not channel.topic:
            return await interaction.response.send_message(
                "This channel is not an active ticket.",
                ephemeral=True,
            )
        if not channel.topic.startswith(TICKET_TOPIC_PREFIX):
            return await interaction.response.send_message(
                "This channel is not an active ticket.",
                ephemeral=True,
            )

        owner_id = int(channel.topic.removeprefix(TICKET_TOPIC_PREFIX).split(":", 1)[0])
        is_owner = interaction.user.id == owner_id
        is_staff = channel.permissions_for(interaction.user).view_channel
        if not (is_owner or is_staff):
            return await interaction.response.send_message(
                "Only the ticket opener or authorized ticket staff can close this ticket.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        disabled_view = TicketCloseView()
        for item in disabled_view.children:
            item.disabled = True
        await interaction.message.edit(view=disabled_view)
        await archive_ticket_channel(
            channel,
            owner_id,
            f"Ticket closed by {interaction.user} ({interaction.user.id})",
        )
        await interaction.followup.send("Ticket closed and archived for staff records.", ephemeral=True)


class AcquisitionTicketModal(discord.ui.Modal):
    game_details = discord.ui.TextInput(
        label="Game name and Roblox game link",
        placeholder="Game name — https://www.roblox.com/games/...",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=300,
    )
    owner_contact = discord.ui.TextInput(
        label="Owner contact information",
        placeholder="Owner's Discord username or other contact",
        required=True,
        max_length=300,
    )
    ccu_history = discord.ui.TextInput(
        label="Current and historical CCU",
        placeholder="Current CCU and recent trend / screenshots available",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=700,
    )
    analytics = discord.ui.TextInput(
        label="Analytics available",
        placeholder="D1/7/30 retention, QPTR, session, revenue, acquisition sources",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=1000,
    )
    owner_interest = discord.ui.TextInput(
        label="Owner interest and other details",
        placeholder="Has the owner confirmed interest in selling? Add context.",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=700,
    )

    def __init__(self):
        super().__init__(title="Submit an Acquisition Opportunity")

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await report_ticket_error(interaction, error, "Acquisition ticket submission")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if not guild:
            return await interaction.followup.send(
                "Acquisition tickets can only be opened in a server.",
                ephemeral=True,
            )
        if guild.id != MAIN_SERVER_GUILD_ID:
            return await interaction.followup.send(
                "Acquisition tickets can only be opened in the main server.",
                ephemeral=True,
            )

        details = str(self.game_details).strip()
        match = ROBLOX_GAME_URL_RE.search(details)
        if not match:
            return await interaction.followup.send(
                "Include a valid Roblox game link in the first field.",
                ephemeral=True,
            )
        game_link = match.group(0).rstrip(".,)")
        game_name = details.replace(match.group(0), "").strip(" \n\t—-:") or "Roblox Experience"

        category = await ensure_ticket_category(guild)

        active_topic_prefix = f"{TICKET_TOPIC_PREFIX}{interaction.user.id}"
        for existing in category.text_channels:
            if existing.topic and (
                existing.topic == active_topic_prefix
                or existing.topic.startswith(f"{active_topic_prefix}:")
            ):
                return await interaction.followup.send(
                    f"You already have an open acquisition ticket: {existing.mention}",
                    ephemeral=True,
                )

        safe_name = re.sub(r"[^a-z0-9-]+", "-", interaction.user.name.casefold()).strip("-")
        safe_name = (safe_name or "member")[:60]
        overwrites = dict(category.overwrites)
        overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        overwrites[interaction.user] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
        )
        if guild.me:
            overwrites[guild.me] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
                attach_files=True,
                embed_links=True,
            )

        channel = await guild.create_text_channel(
            name=f"acquisition-{safe_name}-{interaction.user.id}",
            category=category,
            overwrites=overwrites,
            topic=f"{active_topic_prefix}:pending",
        )
        submission_id = await db.create_acquisition_submission({
            "scout_id": interaction.user.id,
            "guild_id": guild.id,
            "channel_id": channel.id,
            "game_name": game_name,
            "game_link": game_link,
            "owner_contact": str(self.owner_contact),
            "ccu_history": str(self.ccu_history),
            "analytics": str(self.analytics),
            "owner_interest": str(self.owner_interest),
        })
        await channel.edit(topic=f"{active_topic_prefix}:case:{submission_id}")

        embed = discord.Embed(
            title=f"Acquisition Submission #{submission_id}: {game_name[:200]}",
            description=(
                f"**Submitted by:** {interaction.user.mention}\n"
                f"**Game:** {game_link}\n"
                f"**Owner contact:** {self.owner_contact}\n"
                f"**Owner interest:** {self.owner_interest}\n\n"
                f"**Current/historical CCU:**\n{self.ccu_history}\n\n"
                f"**Analytics supplied/available:**\n{self.analytics}"
            ),
            color=discord.Color.blurple(),
        )
        await channel.send(
            content=(
                f"{interaction.user.mention} Upload owner-provided analytics screenshots here "
                "(Day 1/7/30 retention, QPTR, average session, revenue, CCU trends, and acquisition sources). "
                "This is a preliminary submission for executive review, not an acquisition approval. "
                "Do not promise prices or negotiate terms."
            ),
            embed=embed,
            view=TicketCloseView(),
        )
        await interaction.followup.send(
            f"Acquisition submission **#{submission_id}** is open for executive review: {channel.mention}",
            ephemeral=True,
        )


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        await report_ticket_error(interaction, error, "Ticket panel")

    @discord.ui.button(
        label="Submit Acquisition",
        style=discord.ButtonStyle.primary,
        emoji="🎫",
        custom_id="rosearch:ticket:open",
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(AcquisitionTicketModal())


class TicketsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="ticketpanel", description="Post the game acquisition intake panel")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def ticketpanel(self, interaction: discord.Interaction):
        if interaction.guild_id != MAIN_SERVER_GUILD_ID:
            return await interaction.response.send_message(
                "Post the ticket panel in the main server.",
                ephemeral=True,
            )
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Post the ticket panel in a server text channel.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            title="Submit a Game Acquisition Opportunity",
            description=(
                "Found a Roblox experience that may fit GoBig Studios? Submit the game, owner "
                "contact, CCU history, analytics availability, and seller interest below. "
                "One open acquisition submission is allowed per scout."
            ),
            color=discord.Color.blurple(),
        )
        await interaction.channel.send(embed=embed, view=TicketPanelView())
        await interaction.followup.send("Ticket panel posted.", ephemeral=True)


async def setup(bot: commands.Bot):
    bot.add_view(TicketPanelView())
    bot.add_view(TicketCloseView())
    await bot.add_cog(TicketsCog(bot))
