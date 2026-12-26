from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

import database as db
from config import DISCOVERY_GUILD_ID


class ScoutProgramCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @staticmethod
    async def require_acquisitions_server(interaction: discord.Interaction) -> bool:
        if interaction.guild_id == DISCOVERY_GUILD_ID:
            return True
        await interaction.response.send_message(
            "Use this command in the acquisitions server.",
            ephemeral=True,
        )
        return False

    @app_commands.command(name="scout-invite", description="Create a tracked invite for the acquisitions server")
    @app_commands.guild_only()
    @app_commands.default_permissions(create_instant_invite=True)
    async def scout_invite(self, interaction: discord.Interaction):
        if not interaction.guild or interaction.guild.id != DISCOVERY_GUILD_ID:
            return await interaction.response.send_message(
                "Use this command in the acquisitions server.",
                ephemeral=True,
            )
        if not isinstance(interaction.channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Create the invite from an acquisitions-server text channel.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        invite = await interaction.channel.create_invite(
            max_age=0,
            max_uses=0,
            unique=True,
            reason=f"Scout referral invite created by {interaction.user} ({interaction.user.id})",
        )
        await db.save_scout_invite(invite.code, interaction.guild.id, interaction.user.id)
        await interaction.followup.send(
            f"Your tracked acquisitions-server invite: {invite.url}\n"
            "After the member joins, submit them with `/referral-submit` for manual executive review.",
            ephemeral=True,
        )

    @app_commands.command(name="referral-submit", description="Submit a joined member as a scout referral")
    @app_commands.guild_only()
    @app_commands.describe(
        referred_member="The member who joined using your tracked invite",
        invite_code="Code from your /scout-invite link",
        evidence="Why this referral is valuable; executives verify activity and alt status",
    )
    async def referral_submit(
        self,
        interaction: discord.Interaction,
        referred_member: discord.Member,
        invite_code: str,
        evidence: str,
    ):
        if not interaction.guild or referred_member.guild.id != interaction.guild.id:
            return await interaction.response.send_message(
                "The referred member must already be in this server.",
                ephemeral=True,
            )
        if interaction.guild.id != DISCOVERY_GUILD_ID:
            return await interaction.response.send_message(
                "Referral records are managed only in the acquisitions server.",
                ephemeral=True,
            )
        if referred_member.id == interaction.user.id or referred_member.bot:
            return await interaction.response.send_message(
                "Self-referrals and bot accounts do not qualify.",
                ephemeral=True,
            )
        code = invite_code.strip().rstrip("/").rsplit("/", 1)[-1].strip("<>")
        await interaction.response.defer(ephemeral=True)
        try:
            referral_id = await db.create_scout_referral(
                interaction.user.id,
                referred_member.id,
                code,
                evidence,
            )
        except ValueError as exc:
            return await interaction.followup.send(str(exc), ephemeral=True)
        if referral_id is None:
            return await interaction.followup.send(
                "That member already has a referral record; referrals cannot be claimed twice.",
                ephemeral=True,
            )
        await interaction.followup.send(
            f"Referral **#{referral_id}** recorded as pending. It becomes reward-eligible only "
            "after an executive verifies activity and confirms the member is not an alt.",
            ephemeral=True,
        )

    @app_commands.command(name="referral-review", description="Qualify or reject a pending scout referral")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.choices(decision=[
        app_commands.Choice(name="Qualify", value="qualified"),
        app_commands.Choice(name="Reject", value="rejected"),
    ])
    async def referral_review(
        self,
        interaction: discord.Interaction,
        referral_id: int,
        decision: app_commands.Choice[str],
        review_note: str,
    ):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        referral = await db.get_scout_referral(referral_id)
        if not referral:
            return await interaction.followup.send("Referral not found.", ephemeral=True)
        changed = await db.resolve_scout_referral(
            referral_id,
            decision.value,
            interaction.user.id,
            review_note,
        )
        if not changed:
            return await interaction.followup.send(
                "That referral has already been reviewed.",
                ephemeral=True,
            )

        if decision.value == "qualified":
            summary = await db.get_scout_referral_summary(referral["referrer_id"])
            result = (
                f"Qualified referral **#{referral_id}**. "
                f"<@{referral['referrer_id']}> now has {summary['qualified']} qualified referrals; "
                f"proposed cumulative reward eligibility is **{summary['proposed_reward']:,} R$** "
                "(manual payout approval required)."
            )
        else:
            result = f"Referral **#{referral_id}** rejected and recorded."
        await interaction.followup.send(result, ephemeral=True)

    @app_commands.command(name="referral-queue", description="List pending referrals for executive verification")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def referral_queue(self, interaction: discord.Interaction):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        referrals = await db.get_pending_scout_referrals()
        if not referrals:
            return await interaction.followup.send(
                "There are no pending referrals.",
                ephemeral=True,
            )
        embed = discord.Embed(
            title="Pending Scout Referrals",
            description="Verify invite attribution, activity, and non-alt status before using `/referral-review`.",
            color=discord.Color.gold(),
        )
        for referral in referrals:
            embed.add_field(
                name=(
                    f"Referral #{referral['id']} • "
                    f"{discord.utils.format_dt(datetime.fromtimestamp(referral['submitted_at'], timezone.utc), style='R')}"
                ),
                value=(
                    f"Scout: <@{referral['referrer_id']}> • Referred: <@{referral['referred_id']}>\n"
                    f"Invite: `discord.gg/{referral['invite_code']}`\n"
                    f"Evidence: {referral['evidence'][:400] or 'None provided'}"
                ),
                inline=False,
            )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="scout-referrals", description="View your verified referral count and proposed reward eligibility")
    @app_commands.guild_only()
    async def scout_referrals(self, interaction: discord.Interaction):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        summary = await db.get_scout_referral_summary(interaction.user.id)
        await interaction.followup.send(
            f"Qualified: **{summary['qualified']}** • Pending review: **{summary['pending']}** • "
            f"Rejected: **{summary['rejected']}**\n"
            f"Proposed cumulative reward eligibility: **{summary['proposed_reward']:,} R$** "
            "(not an automatic or guaranteed payment).",
            ephemeral=True,
        )

    @app_commands.command(name="acquisition-update", description="Record an executive decision on an acquisition submission")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.choices(status=[
        app_commands.Choice(name="Owner responded", value="owner_responded"),
        app_commands.Choice(name="Executive review", value="executive_review"),
        app_commands.Choice(name="Qualified opportunity", value="qualified_opportunity"),
        app_commands.Choice(name="Terms approved by executives", value="terms_approved"),
        app_commands.Choice(name="Approved for group chat", value="group_chat_approved"),
        app_commands.Choice(name="Rejected", value="rejected"),
        app_commands.Choice(name="Acquired", value="acquired"),
        app_commands.Choice(name="Reward approved", value="reward_approved"),
        app_commands.Choice(name="Reward paid", value="reward_paid"),
    ])
    async def acquisition_update(
        self,
        interaction: discord.Interaction,
        submission_id: int,
        status: app_commands.Choice[str],
        note: str,
    ):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            changed = await db.update_acquisition_submission(
                submission_id,
                status.value,
                note,
                interaction.user.id,
            )
        except ValueError as exc:
            return await interaction.followup.send(str(exc), ephemeral=True)
        if not changed:
            return await interaction.followup.send(
                "Acquisition submission not found.",
                ephemeral=True,
            )
        await interaction.followup.send(
            f"Submission **#{submission_id}** recorded as **{status.name}**. "
            "Decision history was saved.",
            ephemeral=True,
        )

    @app_commands.command(name="acquisition-dashboard", description="View acquisition pipeline counts")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def acquisition_dashboard(self, interaction: discord.Interaction):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        summary = await db.get_acquisition_summary()
        names = (
            "submitted",
            "owner_responded",
            "executive_review",
            "qualified_opportunity",
            "terms_approved",
            "group_chat_approved",
            "rejected",
            "acquired",
            "reward_approved",
            "reward_paid",
        )
        lines = [f"**{name.replace('_', ' ').title()}:** {summary.get(name, 0)}" for name in names]
        await interaction.followup.send(
            "\n".join(lines),
            ephemeral=True,
        )

    @app_commands.command(name="acquisition-queue", description="List active acquisition submissions")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def acquisition_queue(self, interaction: discord.Interaction):
        if not await self.require_acquisitions_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        submissions = await db.get_active_acquisition_submissions()
        if not submissions:
            return await interaction.followup.send(
                "There are no active acquisition submissions.",
                ephemeral=True,
            )
        embed = discord.Embed(
            title="Active Acquisition Submissions",
            description="Open the private ticket for analytics and owner-provided screenshots.",
            color=discord.Color.blurple(),
        )
        for submission in submissions:
            channel = self.bot.get_channel(submission["channel_id"])
            channel_link = channel.mention if channel else f"Channel ID `{submission['channel_id']}`"
            embed.add_field(
                name=f"Submission #{submission['id']} • {submission['status'].replace('_', ' ').title()}",
                value=(
                    f"**{submission['game_name'][:100]}** — {submission['game_link']}\n"
                    f"Scout: <@{submission['scout_id']}> • {channel_link}"
                ),
                inline=False,
            )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="scout-program", description="Post the official scout and acquisition program announcement")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def scout_program(self, interaction: discord.Interaction):
        if not await self.require_acquisitions_server(interaction):
            return
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Post the announcement in a server text channel.",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)

        referral_embed = discord.Embed(
            title="GoBig Studios | Scout Referral Program",
            description=(
                "Help us grow a reliable acquisitions scouting team. Referrals are reviewed "
                "for quality and activity; an invite alone does not qualify."
            ),
            color=discord.Color.gold(),
        )
        referral_embed.add_field(
            name="Referral rewards (proposed cumulative tiers)",
            value=(
                "1 qualified referral — **250 R$**\n"
                "2 qualified referrals — **500 R$**\n"
                "3 qualified referrals — **750 R$**\n"
                "4+ qualified referrals — **1,000 R$ maximum**"
            ),
            inline=False,
        )
        referral_embed.add_field(
            name="How referrals are verified",
            value=(
                "Create your acquisitions-server link with `/scout-invite`, then submit a member "
                "who joined using it with `/referral-submit`. An executive manually checks activity "
                "and confirms the member is not an alternate account before qualifying it. "
                "Inactive members, alts, and random unqualified invites do not count. "
                "Track your status with `/scout-referrals`."
            ),
            inline=False,
        )

        acquisition_embed = discord.Embed(
            title="Game Acquisition Standards and Scout Process",
            description=(
                "CCU is only an initial signal, not an acquisition decision. "
                "A game near 250 CCU may be considered only when its analytics and growth "
                "potential are exceptional."
            ),
            color=discord.Color.blurple(),
        )
        acquisition_embed.add_field(
            name="Priority by concurrent players",
            value=(
                "250–999 CCU — consider only with exceptional analytics\n"
                "1,000–2,999 CCU — high priority\n"
                "3,000–4,999 CCU — very high priority\n"
                "5,000+ CCU — major acquisition opportunity"
            ),
            inline=False,
        )
        acquisition_embed.add_field(
            name="Request from the owner",
            value=(
                "Day 1/7/30 retention, QPTR, average session duration, revenue and monetization, "
                "recent CCU/player trends, player acquisition sources, analytics screenshots, "
                "game quality, and update potential."
            ),
            inline=False,
        )
        acquisition_embed.add_field(
            name="Required process",
            value=(
                "1. Find a promising Roblox experience.\n"
                "2. Contact the owner professionally and ask whether they would consider selling.\n"
                "3. Open an acquisition ticket with the game/link, owner contact, CCU history, "
                "analytics, screenshots, and seller interest.\n"
                "4. Wait for executive review.\n"
                "5. Get any proposed reward/commission terms explicitly approved before they "
                "are discussed. Only then, if authorized, create a group chat with the owner "
                "and executive; add Gecko and the Lead Executive when asked.\n"
                "6. Gecko and the Lead Executive handle negotiations and acquisition decisions."
            ),
            inline=False,
        )
        acquisition_embed.add_field(
            name="Professional outreach example",
            value=(
                "Hey! I’m an acquisition scout representing GoBig Studios. We’re currently "
                "looking to acquire promising Roblox experiences, and your game caught our "
                "attention. Would you be interested in discussing a potential acquisition? "
                "If so, we’d love to review your recent analytics and learn more about the "
                "experience.\nStudio website: [Insert website]"
            ),
            inline=False,
        )
        acquisition_embed.add_field(
            name="Acquisition rewards (proposed; never promise these)",
            value=(
                "Standard: ~1,000 CCU — 5,000 R$; ~1,500 CCU — 7,500 R$; ~2,000+ CCU — 10,000 R$.\n"
                "Major: ~5,000 CCU — 5%; ~7,500 CCU — 7.5%; ~10,000+ CCU — up to 10%.\n"
                "Rewards require a finalized acquisition and prior executive approval. "
                "Commissions, amounts, and terms must be approved before being discussed; "
                "they do not grant ownership or equity."
            ),
            inline=False,
        )
        acquisition_embed.add_field(
            name="No offers or negotiations",
            value=(
                "Scouts must not make financial offers, promise purchase amounts, or negotiate "
                "terms on GoBig Studios’ behalf. Only Gecko and the Lead Executive handle "
                "valuation, offers, agreements, and final decisions. Be professional, respectful, "
                "and accurate. No unnecessary arguments, profanity, inappropriate language, "
                "disrespect, or misleading promises. Keep confidential discussions restricted "
                "to authorized staff."
            ),
            inline=False,
        )

        await interaction.channel.send(embeds=[referral_embed, acquisition_embed])
        await interaction.followup.send("Official scout program announcement posted.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ScoutProgramCog(bot))
