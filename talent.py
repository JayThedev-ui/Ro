import logging
import discord
from discord import app_commands
from discord.ext import commands

import database as db
from config import TALENT_APPLICATION_CHANNEL_ID

LOGGER = logging.getLogger(__name__)

TALENT_CATEGORIES = (
    "ROBLOX AI Developers",
    "Scripters",
    "SFX",
    "VFX",
    "UI",
    "Anims",
)

async def report_interaction_error(
    interaction: discord.Interaction,
    error: Exception,
    context: str,
):
    LOGGER.error(
        "%s failed",
        context,
        exc_info=(type(error), error, error.__traceback__),
    )
    message = "That action failed. Please try again or contact staff."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


class TalentApplicationModal(discord.ui.Modal):
    roblox_username = discord.ui.TextInput(
        label="Roblox username",
        placeholder="Your Roblox username",
        required=True,
        max_length=50,
    )
    portfolio = discord.ui.TextInput(
        label="Portfolio / work links",
        placeholder="Talent Hub, GitHub, YouTube, portfolio...",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=1000,
    )
    experience = discord.ui.TextInput(
        label="Relevant experience",
        placeholder="Previous games, teams, and what you shipped",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=1000,
    )
    ai_tools = discord.ui.TextInput(
        label="AI / MCP / development tools",
        placeholder="How you use AI, MCP servers, Obsidian vaults, etc.",
        required=False,
        style=discord.TextStyle.paragraph,
        max_length=1000,
    )
    availability = discord.ui.TextInput(
        label="Availability",
        placeholder="Hours per week and your timezone",
        required=True,
        max_length=200,
    )

    def __init__(self, category: str):
        super().__init__(title=f"Apply: {category}"[:45])
        self.category = category

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await report_interaction_error(interaction, error, "Talent application submission")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        data = {
            "discord_id": interaction.user.id,
            "discord_name": str(interaction.user),
            "roblox_username": str(self.roblox_username),
            "category": self.category,
            "portfolio": str(self.portfolio),
            "experience": str(self.experience),
            "ai_tools": str(self.ai_tools) or "Not provided",
            "availability": str(self.availability),
        }
        application_id = await db.create_talent_application(data)

        embed = discord.Embed(
            title=f"Talent Application #{application_id}",
            description=f"Interested in **{self.category}**",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(name=data["discord_name"], icon_url=interaction.user.display_avatar.url)
        embed.add_field(name="Discord", value=interaction.user.mention, inline=True)
        embed.add_field(name="Roblox Username", value=data["roblox_username"], inline=True)
        embed.add_field(name="Portfolio / Work", value=data["portfolio"], inline=False)
        embed.add_field(name="Experience", value=data["experience"], inline=False)
        embed.add_field(name="AI / MCP Tools", value=data["ai_tools"], inline=False)
        embed.add_field(name="Availability", value=data["availability"], inline=False)

        review_channel = (
            interaction.client.get_channel(TALENT_APPLICATION_CHANNEL_ID)
            if TALENT_APPLICATION_CHANNEL_ID
            else None
        )
        if not isinstance(review_channel, (discord.TextChannel, discord.Thread)):
            return await interaction.followup.send(
                "Application saved, but no valid talent review channel is configured.",
                ephemeral=True,
            )

        await review_channel.send(embed=embed)
        await interaction.followup.send(
            f"Application #{application_id} submitted for the **{self.category}** team.",
            ephemeral=True,
        )


class TalentPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        await report_interaction_error(interaction, error, "Talent panel interaction")

    @discord.ui.select(
        placeholder="Choose a skill or role",
        custom_id="talent:category",
        min_values=1,
        max_values=1,
        options=[
            discord.SelectOption(
                label="ROBLOX AI Developers",
                description="AI-assisted Roblox scripting, models, and automation",
                emoji="🤖",
            ),
            discord.SelectOption(label="Scripters", description="Roblox Lua scripting", emoji="💻"),
            discord.SelectOption(label="SFX", description="Sound effects", emoji="🔊"),
            discord.SelectOption(label="VFX", description="Visual effects", emoji="✨"),
            discord.SelectOption(label="UI", description="Interface design", emoji="🎨"),
            discord.SelectOption(label="Anims", description="Animation", emoji="🎬"),
        ],
    )
    async def select_category(self, interaction: discord.Interaction, select: discord.ui.Select):
        await interaction.response.send_modal(TalentApplicationModal(select.values[0]))


class TalentCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="talentpanel", description="Post the talent-hub application panel")
    @app_commands.default_permissions(manage_guild=True)
    async def talentpanel(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(
            title="Ro Talent Hub",
            description=(
                "Apply for a role in the internal development team.\n\n"
                "Choose a category below, then submit your Roblox username, portfolio, "
                "experience, tools, and availability.\n\n"
                "You do not need every listed skill. AI-assisted developers and Scripters "
                "who use AI, MCP servers, Obsidian vaults, or similar workflows are welcome."
            ),
            color=discord.Color.gold(),
        )
        embed.add_field(
            name="Open Roles",
            value=(
                "🤖 **ROBLOX AI Developers**\n"
                "💻 **Scripters**\n"
                "🔊 **SFX**\n"
                "✨ **VFX**\n"
                "🎨 **UI**\n"
                "🎬 **Anims**"
            ),
            inline=False,
        )
        await interaction.channel.send(embed=embed, view=TalentPanelView())
        await interaction.followup.send("Talent application panel posted.", ephemeral=True)


async def setup(bot: commands.Bot):
    bot.add_view(TalentPanelView())
    await bot.add_cog(TalentCog(bot))
