import logging
import re
import discord

import database as db
from config import (
    TALENT_APPLICATION_CHANNEL_ID,
    TALENT_SKILL_ROLE_NAMES,
)

LOGGER = logging.getLogger(__name__)

TALENT_CATEGORIES = TALENT_SKILL_ROLE_NAMES
APPLICATION_TITLE_RE = re.compile(r"^Talent Application #(\d+)$")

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
        guild = interaction.guild
        review_channel = (
            discord.utils.find(
                lambda channel: channel.name.casefold() == "application-review",
                guild.text_channels,
            )
            if guild
            else None
        )
        if not isinstance(review_channel, (discord.TextChannel, discord.Thread)):
            review_channel = (
                interaction.client.get_channel(TALENT_APPLICATION_CHANNEL_ID)
                if TALENT_APPLICATION_CHANNEL_ID
                else None
            )
        if not isinstance(review_channel, (discord.TextChannel, discord.Thread)):
            return await interaction.followup.send(
                "The application was not submitted because the `application-review` channel "
                "could not be found. Ask a server administrator to configure it.",
                ephemeral=True,
            )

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
        embed.add_field(name="Status", value="Pending review", inline=False)

        try:
            review_message = await review_channel.send(
                embed=embed,
                view=TalentApplicationReviewView(disabled=True),
            )
            bound = await db.set_talent_application_review_message(
                application_id,
                review_message.id,
            )
            if not bound:
                raise RuntimeError(
                    f"Could not bind review message to application #{application_id}"
                )
            await review_message.edit(view=TalentApplicationReviewView())
        except (discord.HTTPException, RuntimeError):
            LOGGER.exception("Failed to post talent application #%s for review", application_id)
            return await interaction.followup.send(
                f"Application #{application_id} was saved, but I couldn't post it for review. "
                "Please contact a server administrator.",
                ephemeral=True,
            )
        await interaction.followup.send(
            f"Application #{application_id} submitted to the review team for **{self.category}**.",
            ephemeral=True,
        )


class TalentApplicationReviewView(discord.ui.View):
    def __init__(self, disabled: bool = False):
        super().__init__(timeout=None)
        if disabled:
            for component in self.children:
                component.disabled = True

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ):
        await report_interaction_error(interaction, error, "Talent application review")

    async def resolve(self, interaction: discord.Interaction, status: str):
        can_review = bool(
            interaction.guild
            and interaction.user.guild_permissions.manage_guild
        )
        if isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            can_review = can_review or interaction.channel.permissions_for(
                interaction.user
            ).manage_messages
        if not can_review:
            return await interaction.response.send_message(
                "Only authorized application staff can accept or deny applications.",
                ephemeral=True,
            )
        if not interaction.message.embeds:
            return await interaction.response.send_message(
                "This message is missing its application details.",
                ephemeral=True,
            )
        match = APPLICATION_TITLE_RE.match(interaction.message.embeds[0].title or "")
        if not match:
            return await interaction.response.send_message(
                "This message is not a recognized talent application.",
                ephemeral=True,
            )

        application_id = int(match.group(1))
        await interaction.response.defer(ephemeral=True)
        application = await db.get_talent_application(application_id)
        if (
            not application
            or application["review_message_id"] != interaction.message.id
        ):
            return await interaction.followup.send(
                "This is not the registered review message for that application.",
                ephemeral=True,
            )
        changed = await db.resolve_talent_application(
            application_id,
            status,
            interaction.user.id,
            interaction.message.id,
        )
        if not changed:
            return await interaction.followup.send(
                "This application was already reviewed or could not be found.",
                ephemeral=True,
            )

        embed = interaction.message.embeds[0].copy()
        decision = "Accepted" if status == "accepted" else "Denied"
        embed.color = (
            discord.Color.green()
            if status == "accepted"
            else discord.Color.red()
        )
        embed.set_field_at(
            len(embed.fields) - 1,
            name="Status",
            value=f"{decision} by {interaction.user.mention}",
            inline=False,
        )
        embed.set_footer(text=f"Reviewed by {interaction.user}")
        disabled_view = TalentApplicationReviewView()
        for component in disabled_view.children:
            component.disabled = True
        await interaction.message.edit(embed=embed, view=disabled_view)

        dm_result = "Applicant notified."
        if application:
            try:
                applicant = await interaction.client.fetch_user(application["discord_id"])
                await applicant.send(
                    f"Your **{application['category']}** talent application "
                    f"(#{application_id}) was **{decision.lower()}**."
                )
            except discord.Forbidden:
                dm_result = "Applicant's DMs are closed; the decision was recorded."
            except discord.HTTPException:
                LOGGER.exception(
                    "Could not notify applicant %s about application #%s",
                    application["discord_id"],
                    application_id,
                )
                dm_result = "The decision was recorded, but I couldn't DM the applicant."
        await interaction.followup.send(
            f"Application **#{application_id}** {decision.lower()}. {dm_result}",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Accept",
        style=discord.ButtonStyle.success,
        custom_id="talent:review:accept",
    )
    async def accept_application(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        await self.resolve(interaction, "accepted")

    @discord.ui.button(
        label="Deny",
        style=discord.ButtonStyle.danger,
        custom_id="talent:review:deny",
    )
    async def deny_application(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        await self.resolve(interaction, "denied")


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


async def setup(bot):
    bot.add_view(TalentPanelView())
    bot.add_view(TalentApplicationReviewView())
