import discord
from discord import SelectOption, app_commands
from discord.ext import commands
from discord.ui import Select, View

from bot_helpers import is_admin_member
from database import db_connect, guild_scope_id, resolve_event
from ui import app_info_embed, board_view, event_embed, info_embed, trim


def is_admin():
    async def predicate(interaction: discord.Interaction) -> bool:
        return is_admin_member(interaction)

    return app_commands.check(predicate)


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
            ORDER BY updated_at DESC, id DESC
            LIMIT 25
            """,
            (guild_id, f"%{current}%"),
        )
        rows = await cursor.fetchall()
    return [
        app_commands.Choice(name=f"{row['name']} ({row['status']})", value=row["name"])
        for row in rows
    ]


class AdminCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Add or update a card in an event.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    @is_admin()
    async def setup(
        self,
        interaction: discord.Interaction,
        event_name: str,
        category: str,
        value: int,
        task: str,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)
        event_name = event_name.strip()
        category = category.strip()
        task = task.strip()

        if not event_name or not category or not task:
            await interaction.followup.send("Event, category, and task are required.", ephemeral=True)
            return
        if value <= 0:
            await interaction.followup.send("Card value must be greater than zero.", ephemeral=True)
            return

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name, statuses=("setup",))
            if event:
                event_id = event["id"]
            else:
                existing = await resolve_event(db, guild_id, event_name)
                if existing and existing["status"] != "setup":
                    await interaction.followup.send(
                        f"`{event_name}` is {existing['status']}. End or reset it before editing cards.",
                        ephemeral=True,
                    )
                    return
                cursor = await db.execute(
                    """
                    INSERT INTO events (guild_id, name, created_by_discord_id)
                    VALUES (?, ?, ?)
                    """,
                    (guild_id, event_name, interaction.user.id),
                )
                event_id = cursor.lastrowid

            cursor = await db.execute(
                """
                SELECT id FROM cards
                WHERE event_id = ?
                AND category = ? COLLATE NOCASE
                AND value = ?
                """,
                (event_id, category, value),
            )
            card = await cursor.fetchone()
            if card:
                await db.execute(
                    """
                    UPDATE cards
                    SET category = ?, value = ?, task = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (category, value, task, card["id"]),
                )
                action = "Updated"
            else:
                await db.execute(
                    """
                    INSERT INTO cards (event_id, category, value, task)
                    VALUES (?, ?, ?, ?)
                    """,
                    (event_id, category, value, task),
                )
                action = "Added"

            await db.execute(
                "UPDATE events SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (event_id,),
            )
            await db.commit()

        await interaction.followup.send(
            f"{action} `{category}` for `{value}` points in `{event_name}`.",
            ephemeral=True,
        )

    @app_commands.command(name="info", description="Show how the bot works and how to set it up.")
    @app_commands.describe(event_name="Admins: show status counts for a specific event.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    async def info(self, interaction: discord.Interaction, event_name: str | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not event_name:
            await interaction.followup.send(embed=app_info_embed(), ephemeral=True)
            return

        if not is_admin_member(interaction):
            await interaction.followup.send(
                "Only admins can inspect event control stats. Leave `event_name` blank for the setup guide.",
                ephemeral=True,
            )
            return

        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name)
            if not event:
                await interaction.followup.send("Event not found.", ephemeral=True)
                return

            players, cards, pending = await self._event_counts(db, event["id"])
            await db.commit()

        await interaction.followup.send(
            embed=info_embed(event["name"], event["status"], players, cards, pending),
            ephemeral=True,
        )

    @app_commands.command(name="run", description="Start an event and post the playable board.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    @is_admin()
    async def run(self, interaction: discord.Interaction, event_name: str):
        await interaction.response.defer(thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name)
            if not event:
                await interaction.followup.send("Event not found.", ephemeral=True)
                return

            event_id = event["id"]
            cursor = await db.execute(
                "SELECT COUNT(*) AS count FROM cards WHERE event_id = ?",
                (event_id,),
            )
            card_count = (await cursor.fetchone())["count"]
            if card_count == 0:
                await interaction.followup.send("No cards are set up for this event.", ephemeral=True)
                return

            await db.execute(
                """
                UPDATE events
                SET status = 'running', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (event_id,),
            )

            categories, values, cards = await self._board_data(db, event_id)
            players, _, pending = await self._event_counts(db, event_id)
            await db.commit()

        embed = event_embed(
            event["name"],
            "running",
            players,
            card_count,
            categories,
            values,
            pending,
        )
        if len(categories) > 25:
            embed.add_field(
                name="Large Board",
                value="Showing the first 25 categories in the selector.",
                inline=False,
            )

        await interaction.followup.send(
            embed=embed,
            view=board_view(event_id, cards, categories, values),
        )

    @app_commands.command(name="review", description="Review pending player submissions.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    @is_admin()
    async def review(self, interaction: discord.Interaction, event_name: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name)
            if not event:
                await interaction.followup.send("Event not found.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT p.id, p.card_id, p.user_id, u.username, c.category, c.value
                FROM plays p
                JOIN users u ON u.id = p.user_id
                JOIN cards c ON c.id = p.card_id
                WHERE p.event_id = ?
                AND p.status = 'pending'
                ORDER BY p.created_at ASC
                LIMIT 25
                """,
                (event["id"],),
            )
            pending = await cursor.fetchall()

        if not pending:
            await interaction.followup.send("No pending reviews for this event.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"Pending Reviews · {event['name']}",
            description="\n".join(
                f"**{row['username']}** · {row['category']} `{row['value']}` pts"
                for row in pending[:10]
            ),
            color=0xF59E0B,
        )
        view = View(timeout=300)
        view.add_item(
            Select(
                placeholder="Choose a submission",
                custom_id=f"sj:review:{event['id']}",
                options=[
                    SelectOption(
                        label=trim(f"{row['username']} · {row['category']}", 80),
                        value=f"{row['card_id']}:{row['user_id']}",
                        description=f"{row['value']} points",
                        emoji="🕒",
                    )
                    for row in pending
                ],
            )
        )
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="end", description="End a running event.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    @is_admin()
    async def end(self, interaction: discord.Interaction, event_name: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name)
            if not event:
                await interaction.followup.send("Event not found.", ephemeral=True)
                return

            await db.execute(
                """
                UPDATE events
                SET status = 'ended', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (event["id"],),
            )
            await db.commit()

        await interaction.followup.send(f"`{event['name']}` has ended.", ephemeral=True)

    @app_commands.command(name="reset", description="Reset an event to setup mode and remove its plays.")
    @app_commands.autocomplete(event_name=event_autocomplete)
    @is_admin()
    async def reset(self, interaction: discord.Interaction, event_name: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name)
            if not event:
                await interaction.followup.send("Event not found.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT user_id, SUM(points_awarded) AS points
                FROM plays
                WHERE event_id = ?
                GROUP BY user_id
                """,
                (event["id"],),
            )
            awarded = await cursor.fetchall()
            for row in awarded:
                await db.execute(
                    """
                    UPDATE users
                    SET points = MAX(points - ?, 0), updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (row["points"] or 0, row["user_id"]),
                )

            await db.execute(
                "UPDATE events SET status = 'setup', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (event["id"],),
            )
            await db.execute("DELETE FROM event_players WHERE event_id = ?", (event["id"],))
            await db.execute("DELETE FROM plays WHERE event_id = ?", (event["id"],))
            await db.commit()

        await interaction.followup.send(
            f"`{event['name']}` is back in setup mode and event scores were cleared.",
            ephemeral=True,
        )

    async def _event_counts(self, db, event_id: int) -> tuple[int, int, int]:
        cursor = await db.execute(
            "SELECT COUNT(*) AS count FROM event_players WHERE event_id = ?",
            (event_id,),
        )
        players = (await cursor.fetchone())["count"]
        cursor = await db.execute(
            "SELECT COUNT(*) AS count FROM cards WHERE event_id = ?",
            (event_id,),
        )
        cards = (await cursor.fetchone())["count"]
        cursor = await db.execute(
            """
            SELECT COUNT(*) AS count FROM plays
            WHERE event_id = ? AND status = 'pending'
            """,
            (event_id,),
        )
        pending = (await cursor.fetchone())["count"]
        return players, cards, pending

    async def _board_data(self, db, event_id: int):
        cursor = await db.execute(
            """
            SELECT category FROM cards
            WHERE event_id = ?
            GROUP BY category
            ORDER BY MIN(id)
            """,
            (event_id,),
        )
        categories = [row["category"] for row in await cursor.fetchall()]

        cursor = await db.execute(
            """
            SELECT value FROM cards
            WHERE event_id = ?
            GROUP BY value
            ORDER BY value
            """,
            (event_id,),
        )
        values = [row["value"] for row in await cursor.fetchall()]

        cursor = await db.execute(
            """
            SELECT id, category, value FROM cards
            WHERE event_id = ?
            ORDER BY value, category
            """,
            (event_id,),
        )
        cards = [dict(row) for row in await cursor.fetchall()]
        return categories, values, cards


async def setup(bot):
    await bot.add_cog(AdminCog(bot))
