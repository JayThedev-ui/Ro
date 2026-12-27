import discord
from discord import app_commands
from discord.ext import commands

import database as db
from config import GUILD_ID


ANSWERS = ["A", "B", "C", "D", "B"]


class ExamReviewView(discord.ui.View):
    def __init__(self, candidate_id: int):
        super().__init__(timeout=86400)
        self.candidate_id = candidate_id

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(
                "You need Manage Roles permission to review exam results.",
                ephemeral=True
            )
            return False

        if not interaction.guild or interaction.guild.id != GUILD_ID:
            await interaction.response.send_message(
                "This review is not for this server.",
                ephemeral=True
            )
            return False

        return True

    @discord.ui.button(
        label="Approve and Grant Access",
        style=discord.ButtonStyle.success
    )
    async def approve(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        guild = interaction.guild

        if guild is None:
            return await interaction.response.send_message(
                "This can only be reviewed inside the server.",
                ephemeral=True
            )

        role = discord.utils.get(
            guild.roles,
            name="Game Bot Access"
        )

        if role is None:
            return await interaction.response.send_message(
                "Create a role named Game Bot Access first.",
                ephemeral=True
            )

        bot_member = guild.me

        if bot_member is None or role >= bot_member.top_role:
            return await interaction.response.send_message(
                "Move the bot's role above Game Bot Access in "
                "Server Settings → Roles.",
                ephemeral=True
            )

        member = guild.get_member(self.candidate_id)

        if member is None:
            try:
                member = await guild.fetch_member(
                    self.candidate_id
                )
            except discord.NotFound:
                return await interaction.response.send_message(
                    "That user is no longer in the server.",
                    ephemeral=True
                )

        try:
            await member.add_roles(
                role,
                reason="GoBig Studios scout exam approved"
            )
        except discord.Forbidden:
            return await interaction.response.send_message(
                "I don't have permission to grant that role.",
                ephemeral=True
            )

        for item in self.children:
            item.disabled = True

        await interaction.response.edit_message(
            content=(
                f"Approved by {interaction.user.mention}. "
                f"{member.mention} received {role.mention}."
            ),
            view=self
        )

    @discord.ui.button(
        label="Deny",
        style=discord.ButtonStyle.danger
    )
    async def deny(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        for item in self.children:
            item.disabled = True

        await interaction.response.edit_message(
            content=f"Exam result denied by {interaction.user.mention}.",
            view=self
        )


class ExamModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="GoBig Studios Scout Exam")

        self.q1 = discord.ui.TextInput(
            label="1. Main scouting goal? A/B/C/D",
            placeholder="A: Find games and opportunities",
            max_length=1
        )

        self.q2 = discord.ui.TextInput(
            label="2. Better game target? A/B/C/D",
            placeholder="B: Quality game with 500+ players, growing",
            max_length=1
        )

        self.q3 = discord.ui.TextInput(
            label="3. Before contacting an owner? A/B/C/D",
            placeholder="C: Investigate the game and creator",
            max_length=1
        )

        self.q4 = discord.ui.TextInput(
            label="4. Can scouts promise deals? A/B/C/D",
            placeholder="D: No, the team evaluates deals",
            max_length=1
        )

        self.q5 = discord.ui.TextInput(
            label="5. Does passing grant access? A/B/C/D",
            placeholder="B: No, administrator approval is needed",
            max_length=1
        )

        self.add_item(self.q1)
        self.add_item(self.q2)
        self.add_item(self.q3)
        self.add_item(self.q4)
        self.add_item(self.q5)

    async def on_submit(
        self,
        interaction: discord.Interaction
    ):
        submitted = [
            self.q1.value.upper().strip(),
            self.q2.value.upper().strip(),
            self.q3.value.upper().strip(),
            self.q4.value.upper().strip(),
            self.q5.value.upper().strip()
        ]

        if any(answer not in {"A", "B", "C", "D"} for answer in submitted):
            return await interaction.response.send_message(
                "Every answer must be A, B, C, or D. Please try again.",
                ephemeral=True
            )

        score = sum(
            submitted[index] == ANSWERS[index]
            for index in range(len(ANSWERS))
        )

        if score < 4:
            return await interaction.response.send_message(
                f"You scored **{score}/5**. You need **4/5** to pass. "
                "Please review the Scout Guide and try again.",
                ephemeral=True
            )

        if interaction.guild is None or interaction.guild.id != GUILD_ID:
            return await interaction.response.send_message(
                "Take the exam inside the RoSearch server.",
                ephemeral=True
            )

        channel = await interaction.client.get_feature_channel(
            "exam_submissions"
        )

        if channel is None:
            return await interaction.response.send_message(
                "No Exam Submissions channel has been assigned yet. "
                "Contact an administrator. Your result was not submitted.",
                ephemeral=True
            )

        embed = discord.Embed(
            title="Scout Exam Passed — Awaiting Review",
            description=(
                f"**Candidate:** {interaction.user.mention}\n"
                f"**Score:** {score}/5\n"
                "**Status:** Waiting for administrator approval"
            ),
            color=discord.Color.gold()
        )

        await channel.send(
            embed=embed,
            view=ExamReviewView(interaction.user.id)
        )

        await interaction.response.send_message(
            f"You passed with **{score}/5**! Your result was sent "
            "for administrator review. You will only receive "
            "Game Bot Access if an administrator approves you.",
            ephemeral=True
        )


class ExamCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="exam",
        description="Take the GoBig Studios Scout Exam"
    )
    async def exam(
        self,
        interaction: discord.Interaction
    ):
        if interaction.guild is None or interaction.guild.id != GUILD_ID:
            return await interaction.response.send_message(
                "Use this command in the RoSearch server.",
                ephemeral=True
            )

        await interaction.response.send_modal(ExamModal())


async def setup(bot: commands.Bot):
    await bot.add_cog(ExamCog(bot))
