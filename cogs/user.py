import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from bot_helpers import display_name
from database import db_connect, guild_scope_id, resolve_event, resolve_user
from ui import leaderboard_embed, status_chip


async def event_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    guild_id = guild_scope_id(interaction.guild_id)
    async with db_connect() as db:
        cursor = await db.execute(
            """
            SELECT name, status FROM events
            WHERE guild_id IN (?, 0)
            AND name LIKE ?
            ORDER BY status = 'running' DESC, updated_at DESC
            LIMIT 25
            """,
            (guild_id, f"%{current}%"),
        )
        rows = await cursor.fetchall()
    return [
        app_commands.Choice(name=f"{row['name']} ({row['status']})", value=row["name"])
        for row in rows
    ]


class UserCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="register", description="Create or update your player profile.")
    async def register(
        self,
        interaction: discord.Interaction,
        username: str,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)
        username = username.strip()

        if len(username) < 2 or len(username) > 32:
            await interaction.followup.send(
                "Username must be between 2 and 32 characters.",
                ephemeral=True,
            )
            return

        async with db_connect() as db:
            existing = await resolve_user(db, guild_id, interaction.user.id)
            try:
                if existing:
                    await db.execute(
                        """
                        UPDATE users
                        SET username = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (username, existing["id"]),
                    )
                    message = f"Updated your profile as `{username}`."
                else:
                    await db.execute(
                        """
                        INSERT INTO users (guild_id, discord_id, username)
                        VALUES (?, ?, ?)
                        """,
                        (guild_id, interaction.user.id, username),
                    )
                    message = f"Registered `{username}`."
                await db.commit()
            except aiosqlite.IntegrityError:
                await interaction.followup.send(
                    "That username is already taken in this server.",
                    ephemeral=True,
                )
                return

        await interaction.followup.send(message, ephemeral=True)

    @app_commands.command(name="leaderboard", description="Show the server or event leaderboard.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        event_name: str | None = None,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            if event_name:
                event = await resolve_event(db, guild_id, event_name)
                if not event:
                    await interaction.followup.send("Event not found.", ephemeral=True)
                    return

                cursor = await db.execute(
                    """
                    SELECT u.username, COALESCE(SUM(p.points_awarded), 0) AS score
                    FROM event_players ep
                    JOIN users u ON u.id = ep.user_id
                    LEFT JOIN plays p ON p.user_id = u.id AND p.event_id = ep.event_id
                    WHERE ep.event_id = ?
                    GROUP BY u.id
                    ORDER BY score DESC, u.username
                    LIMIT 10
                    """,
                    (event["id"],),
                )
                title = f"Leaderboard · {event['name']}"
            else:
                cursor = await db.execute(
                    """
                    SELECT username, points AS score
                    FROM users
                    WHERE guild_id = ?
                    ORDER BY points DESC, username
                    LIMIT 10
                    """,
                    (guild_id,),
                )
                title = "Sales Skills Leaderboard"

            rows = [(row["username"], row["score"]) for row in await cursor.fetchall()]

        await interaction.followup.send(
            embed=leaderboard_embed(title, rows),
            ephemeral=True,
        )

    @app_commands.command(name="events", description="Show available sales events.")
    async def events(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            cursor = await db.execute(
                """
                SELECT e.name, e.status, COUNT(c.id) AS cards
                FROM events e
                LEFT JOIN cards c ON c.event_id = e.id
                WHERE e.guild_id IN (?, 0)
                GROUP BY e.id
                ORDER BY e.status = 'running' DESC, e.updated_at DESC, e.id DESC
                LIMIT 15
                """,
                (guild_id,),
            )
            rows = await cursor.fetchall()

        embed = discord.Embed(title="Sales Events", color=0x2563EB)
        if not rows:
            embed.description = "No events have been created yet."
        else:
            embed.description = "\n".join(
                f"{status_chip(row['status'])} **{row['name']}** · `{row['cards']}` cards"
                for row in rows
            )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="profile", description="Show your player profile.")
    async def profile(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            user = await resolve_user(db, guild_id, interaction.user.id)
            if not user:
                await interaction.followup.send("Register first with `/register`.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT
                    COUNT(DISTINCT ep.event_id) AS events_joined,
                    SUM(CASE WHEN p.status = 'pending' THEN 1 ELSE 0 END) AS pending
                FROM event_players ep
                LEFT JOIN plays p ON p.event_id = ep.event_id AND p.user_id = ep.user_id
                WHERE ep.user_id = ?
                """,
                (user["id"],),
            )
            stats = await cursor.fetchone()

        embed = discord.Embed(
            title=f"Player Profile · {user['username']}",
            color=0x22C55E,
        )
        embed.add_field(name="Discord", value=display_name(interaction.user), inline=True)
        embed.add_field(name="Total Points", value=f"`{user['points']}`", inline=True)
        embed.add_field(name="Events Joined", value=str(stats["events_joined"] or 0), inline=True)
        embed.add_field(name="Pending Reviews", value=str(stats["pending"] or 0), inline=True)
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(UserCog(bot))
