import logging
import re
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
import database as db
from config import MAIN_SERVER_GUILD_ID, PRIORITY_CHANNEL_ID
from tickets import (
    TICKET_TOPIC_PREFIX,
    TicketCloseView,
    archive_ticket_channel,
    ensure_ticket_category,
)

OWNER_ID_PATTERN = re.compile(r"\b(\d{17,20})\b")
LOGGER = logging.getLogger(__name__)

class PersistentClaimView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        LOGGER.error(
            "Claim panel interaction failed",
            exc_info=(type(error), error, error.__traceback__),
        )
        message = "That action failed. Please try again or contact staff."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    @staticmethod
    def universe_id_from_message(message: discord.Message) -> int | None:
        if not message.embeds:
            return None
        text = message.embeds[0].description or ""
        match = re.search(r"Universe ID:\s*\**\s*`?(\d+)`?", text)
        return int(match.group(1)) if match else None

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.success, custom_id="rosearch:claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        uid = self.universe_id_from_message(interaction.message)
        if not uid:
            return await interaction.followup.send("I couldn't identify this game. Please contact staff.", ephemeral=True)
        game = await db.get_game(uid)
        if not game:
            return await interaction.followup.send("This game is no longer in the database.", ephemeral=True)
        if (
            game["status"] == "claimed"
            and (game.get("claim_expires_at") or 0) <= time.time()
        ):
            await db.reset_expired_claim(uid)
            game = await db.get_game(uid)
        if game["status"] == "verified":
            return await interaction.followup.send("This lead has already been verified.", ephemeral=True)
        if game["status"] == "claimed" and (game.get("claim_expires_at") or 0) > time.time():
            if game.get("claimed_by") == interaction.user.id and game.get("claim_channel_id"):
                return await interaction.followup.send(
                    f"Your claim ticket is already open: <#{game['claim_channel_id']}>.",
                    ephemeral=True,
                )
            return await interaction.followup.send(f"Already claimed by <@{game['claimed_by']}>.", ephemeral=True)
        active = await db.get_active_claim_for_user(interaction.user.id)
        if active:
            return await interaction.followup.send(f"You already have an active claim for **{active['name']}**.", ephemeral=True)

        guild = interaction.guild
        if not guild or guild.id != MAIN_SERVER_GUILD_ID:
            return await interaction.followup.send(
                "Claim tickets can only be opened in the main server.",
                ephemeral=True,
            )
        try:
            category = await ensure_ticket_category(guild)
        except discord.HTTPException:
            LOGGER.exception("Could not ensure the Tickets category for a game claim")
            return await interaction.followup.send(
                "I couldn't access the Tickets category. Please contact staff.",
                ephemeral=True,
            )

        expiry = await db.claim_game(uid, interaction.user.id)
        if not expiry:
            return await interaction.followup.send("Someone else claimed this lead first. Refresh and try another.", ephemeral=True)

        safe_name = re.sub(r"[^a-z0-9-]+", "-", game["name"].casefold()).strip("-")[:55] or "game"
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

        claim_channel = None
        try:
            claim_channel = await guild.create_text_channel(
                name=f"claim-{safe_name}-{interaction.user.id}",
                category=category,
                overwrites=overwrites,
                topic=f"{TICKET_TOPIC_PREFIX}{interaction.user.id}:claim:{uid}",
                reason=f"Private scout claim ticket for game {uid}",
            )
            if not await db.set_claim_channel(uid, interaction.user.id, claim_channel.id):
                raise RuntimeError("The claim ticket could not be linked to the active claim.")

            embed = discord.Embed(
                title=f"Scout Claim: {game['name']}",
                description=(
                    f"Claimed by {interaction.user.mention} until "
                    f"<t:{expiry}:F> (<t:{expiry}:R>).\n"
                    f"[Open Roblox experience](https://www.roblox.com/games/{game.get('place_id') or uid})"
                ),
                color=discord.Color.blurple(),
            )
            embed.add_field(
                name="What to do",
                value=(
                    "Contact the game owner professionally and ask whether they are interested "
                    "in discussing a potential acquisition. Do not make financial offers, promise "
                    "amounts, or negotiate terms on GoBig Studios' behalf."
                ),
                inline=False,
            )
            embed.add_field(
                name="Submit outreach proof here",
                value=(
                    "Within 2 hours, send **the owner's numeric Discord ID (17–20 digits) and "
                    "an image screenshot showing your outreach in the same message in this ticket**. "
                    "Staff will verify it and record your scout points."
                ),
                inline=False,
            )
            await claim_channel.send(
                content=f"{interaction.user.mention} — this is your private claim ticket.",
                embed=embed,
                view=TicketCloseView(),
            )
        except (discord.HTTPException, RuntimeError):
            LOGGER.exception("Could not create ticket for claim of game %s", uid)
            await db.release_claim(uid, interaction.user.id)
            if claim_channel:
                try:
                    await claim_channel.delete(reason="Claim ticket setup failed; releasing the claim")
                except discord.HTTPException:
                    LOGGER.exception("Could not remove incomplete claim ticket %s", claim_channel.id)
            return await interaction.followup.send(
                "I couldn't create your claim ticket, so the claim was released. Please try again.",
                ephemeral=True,
            )

        await interaction.followup.send(
            f"Claimed **{game['name']}**. Your private ticket is {claim_channel.mention}; "
            "submit the owner's Discord ID and outreach screenshot there within 2 hours.",
            ephemeral=True,
        )

    @discord.ui.button(label="Priority", style=discord.ButtonStyle.primary, custom_id="rosearch:priority")
    async def priority(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        uid = self.universe_id_from_message(interaction.message)
        game = await db.get_game(uid) if uid else None
        discovery_channels = getattr(interaction.client, "discovery_channels", {})
        priority_channel_id = discovery_channels.get("priority") or PRIORITY_CHANNEL_ID
        channel = interaction.client.get_channel(priority_channel_id) if priority_channel_id else None
        if not game:
            return await interaction.followup.send("Game not found.", ephemeral=True)
        if not channel:
            return await interaction.followup.send("Priority channel is not configured or unavailable.", ephemeral=True)
        embed = interaction.message.embeds[0].copy()
        embed.color = discord.Color.blurple()
        await channel.send(content=f"🚨 Priority lead flagged by {interaction.user.mention}", embed=embed, view=PersistentClaimView())
        await interaction.followup.send("Priority lead posted.", ephemeral=True)

class ClaimsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.expiry_loop.start()

    def cog_unload(self):
        self.expiry_loop.cancel()

    @tasks.loop(minutes=2)
    async def expiry_loop(self):
        for game in await db.get_expired_claims():
            await db.reset_expired_claim(game["universe_id"])
            channel = self.bot.get_channel(game.get("channel_id") or 0)
            if channel and game.get("message_id"):
                try:
                    msg = await channel.fetch_message(game["message_id"])
                    await msg.edit(view=PersistentClaimView())
                except (discord.HTTPException, AttributeError):
                    pass
            claim_channel = self.bot.get_channel(game.get("claim_channel_id") or 0)
            if isinstance(claim_channel, discord.TextChannel):
                try:
                    await claim_channel.send(
                        f"⏰ The claim for **{game['name']}** expired. The lead is available again."
                    )
                    await archive_ticket_channel(
                        claim_channel,
                        game["claimed_by"],
                        f"Claim expired for game {game['universe_id']}",
                    )
                except discord.HTTPException:
                    LOGGER.exception("Could not archive expired claim ticket %s", claim_channel.id)

    @expiry_loop.before_loop
    async def before_expiry_loop(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        active = (
            await db.get_active_claim_for_ticket(message.channel.id)
            if message.guild
            else await db.get_active_claim_for_user(message.author.id)
        )
        if active and active["claimed_by"] != message.author.id:
            return
        if not active:
            return
        match = OWNER_ID_PATTERN.search(message.content)
        image_attached = any((a.content_type or "").startswith("image/") for a in message.attachments)
        if not match or not image_attached:
            location = "in this ticket" if message.guild else "in the same DM"
            await message.reply(
                f"Please send both the owner's 17–20 digit Discord ID and a screenshot image {location}."
            )
            return
        ok = await db.verify_claim(active["universe_id"], message.author.id, active["sp_value"])
        if not ok:
            return await message.reply("I couldn't verify that claim. It may have expired or already been processed.")
        await message.reply(f"✅ Proof recorded for **{active['name']}**. You earned **{active['sp_value']} SP**.")
        channel = self.bot.get_channel(active.get("channel_id") or 0)
        if channel and active.get("message_id"):
            try:
                msg = await channel.fetch_message(active["message_id"])
                embed = msg.embeds[0]
                embed.color = discord.Color.purple()
                embed.add_field(name="Verified Scout", value=message.author.mention, inline=False)
                view = discord.ui.View()
                view.add_item(discord.ui.Button(label="Verified", style=discord.ButtonStyle.secondary, disabled=True))
                await msg.edit(embed=embed, view=view)
            except (discord.HTTPException, IndexError):
                pass

    @app_commands.command(name="scout", description="View a scout's points and verified activity")
    async def scout(self, interaction: discord.Interaction, user: discord.Member | None = None):
        await interaction.response.defer()
        target = user or interaction.user
        profile = await db.get_scout_profile(target.id)
        referrals = await db.get_scout_referral_summary(target.id)
        acquisition_summary = await db.get_scout_acquisition_summary(target.id)
        embed = discord.Embed(title=f"Scout Profile — {target.display_name}", color=discord.Color.blurple())
        embed.add_field(name="Scout Points", value=f"{profile['points']} SP")
        embed.add_field(name="Verified Claims", value=str(profile["verified_claims"]))
        embed.add_field(name="Approved Deals", value=str(profile["approved_gcs"]))
        embed.add_field(name="Qualified Referrals", value=str(referrals["qualified"]))
        embed.add_field(name="Proposed Referral Reward", value=f"{referrals['proposed_reward']:,} R$")
        embed.add_field(name="Acquisition Tickets", value=str(acquisition_summary["submitted"]))
        embed.add_field(name="Owner Responses", value=str(acquisition_summary["owner_responses"]))
        embed.add_field(name="Qualified Opportunities", value=str(acquisition_summary["qualified"]))
        embed.add_field(name="Acquired Games", value=str(acquisition_summary["acquired"]))
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="setmain", description="Link this account to your main Discord account")
    @app_commands.describe(main_account_id="Numeric Discord user ID of your main account")
    async def setmain(self, interaction: discord.Interaction, main_account_id: str):
        if not main_account_id.isdigit() or not (17 <= len(main_account_id) <= 20):
            return await interaction.response.send_message("Enter a valid 17–20 digit Discord user ID.", ephemeral=True)
        if int(main_account_id) == interaction.user.id:
            return await interaction.response.send_message("That is already your current account.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await db.set_main_account(interaction.user.id, int(main_account_id))
        await interaction.followup.send("Your scout points will be credited to the linked main account.", ephemeral=True)

async def setup(bot: commands.Bot):
    bot.add_view(PersistentClaimView())
    await bot.add_cog(ClaimsCog(bot))
