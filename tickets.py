import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

from config import DISCOVERY_CATEGORY_NAME


LOGGER = logging.getLogger(__name__)
TICKET_TOPIC_PREFIX = "rosearch-ticket-owner:"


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

        owner_id = int(channel.topic.removeprefix(TICKET_TOPIC_PREFIX))
        is_owner = interaction.user.id == owner_id
        is_staff = interaction.user.guild_permissions.manage_channels
        if not (is_owner or is_staff):
            return await interaction.response.send_message(
                "Only the ticket opener or a staff member with Manage Channels can close this ticket.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        await channel.delete(reason=f"Ticket closed by {interaction.user} ({interaction.user.id})")
        await interaction.followup.send("Ticket closed.", ephemeral=True)


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        await report_ticket_error(interaction, error, "Ticket panel")

    @discord.ui.button(
        label="Open a Ticket",
        style=discord.ButtonStyle.primary,
        emoji="🎫",
        custom_id="rosearch:ticket:open",
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if not guild:
            return await interaction.followup.send(
                "Tickets can only be opened in a server.",
                ephemeral=True,
            )

        category = discord.utils.get(guild.categories, name=DISCOVERY_CATEGORY_NAME)
        if not category:
            category = await guild.create_category(DISCOVERY_CATEGORY_NAME)

        for existing in category.text_channels:
            if existing.topic == f"{TICKET_TOPIC_PREFIX}{interaction.user.id}":
                return await interaction.followup.send(
                    f"You already have an open ticket: {existing.mention}",
                    ephemeral=True,
                )

        safe_name = re.sub(r"[^a-z0-9-]+", "-", interaction.user.name.casefold()).strip("-")
        safe_name = (safe_name or "member")[:70]
        channel_name = f"ticket-{safe_name}-{interaction.user.id % 10000:04d}"
        overwrites = dict(category.overwrites)
        overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        overwrites[interaction.user] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
        )
        bot_member = guild.me
        if bot_member:
            overwrites[bot_member] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
                attach_files=True,
                embed_links=True,
            )

        channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            topic=f"{TICKET_TOPIC_PREFIX}{interaction.user.id}",
        )
        await channel.send(
            f"{interaction.user.mention} Welcome! Describe what you need help with. "
            "Staff will respond here.",
            view=TicketCloseView(),
        )
        await interaction.followup.send(
            f"Your private ticket is ready: {channel.mention}",
            ephemeral=True,
        )


class TicketsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="ticketpanel", description="Post the support ticket panel")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def ticketpanel(self, interaction: discord.Interaction):
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Post the ticket panel in a server text channel.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            title="Support Tickets",
            description=(
                "Need help? Open a private ticket with the button below. "
                "Please create one ticket at a time and explain what you need."
            ),
            color=discord.Color.blurple(),
        )
        await interaction.channel.send(embed=embed, view=TicketPanelView())
        await interaction.followup.send("Ticket panel posted.", ephemeral=True)


async def setup(bot: commands.Bot):
    bot.add_view(TicketPanelView())
    bot.add_view(TicketCloseView())
    await bot.add_cog(TicketsCog(bot))
