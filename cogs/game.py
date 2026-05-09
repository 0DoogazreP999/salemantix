import aiosqlite
import discord
from discord import SelectOption, app_commands
from discord.ext import commands
from discord.ui import Select, View

from bot_helpers import is_admin_member
from database import db_connect, guild_scope_id, resolve_event, resolve_user
from ui import category_view, challenge_embed, score_view, status_chip, submit_view, trim


async def running_event_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    guild_id = guild_scope_id(interaction.guild_id)
    async with db_connect() as db:
        cursor = await db.execute(
            """
            SELECT name FROM events
            WHERE guild_id IN (?, 0)
            AND status = 'running'
            AND name LIKE ?
            ORDER BY updated_at DESC
            LIMIT 25
            """,
            (guild_id, f"%{current}%"),
        )
        rows = await cursor.fetchall()
    return [app_commands.Choice(name=row["name"], value=row["name"]) for row in rows]


class GameCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="play", description="Join a running sales event.")
    @app_commands.autocomplete(event_name=running_event_autocomplete)
    async def play(self, interaction: discord.Interaction, event_name: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            event = await resolve_event(db, guild_id, event_name, statuses=("running",))
            if not event:
                await interaction.followup.send("That event is not running.", ephemeral=True)
                return

            user = await resolve_user(db, guild_id, interaction.user.id)
            if not user:
                await interaction.followup.send("Register first with `/register`.", ephemeral=True)
                return

            try:
                await db.execute(
                    """
                    INSERT INTO event_players (event_id, user_id)
                    VALUES (?, ?)
                    """,
                    (event["id"], user["id"]),
                )
                await db.commit()
                message = f"You joined `{event['name']}`."
            except aiosqlite.IntegrityError:
                message = f"You are already in `{event['name']}`."

        await interaction.followup.send(message, ephemeral=True)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return

        custom_id = (interaction.data or {}).get("custom_id", "")
        if not custom_id:
            return

        if custom_id.startswith("sj:card:"):
            await self._handle_card(interaction, int(custom_id.split(":")[2]))
        elif custom_id.startswith("card_"):
            await self._handle_card(interaction, int(custom_id.split("_")[1]))
        elif custom_id.startswith("sj:submit:"):
            _, _, card_id, discord_id = custom_id.split(":")
            await self._handle_submit(interaction, int(card_id), int(discord_id))
        elif custom_id.startswith("sj:score:"):
            _, _, status, card_id, user_id = custom_id.split(":")
            await self._handle_score(interaction, status, int(card_id), int(user_id))
        elif custom_id.startswith("sj:assign:"):
            await self._handle_assign(interaction, int(custom_id.split(":")[2]))
        elif custom_id.startswith("sj:category:"):
            await self._handle_category(interaction, int(custom_id.split(":")[2]))
        elif custom_id.startswith("sj:review:"):
            await self._handle_review(interaction)

    async def _handle_card(self, interaction: discord.Interaction, card_id: int) -> None:
        guild_id = guild_scope_id(interaction.guild_id)

        async with db_connect() as db:
            card = await self._card_with_event(db, card_id)
            if not card:
                await interaction.response.send_message("Card not found.", ephemeral=True)
                return
            if card["guild_id"] not in (guild_id, 0):
                await interaction.response.send_message("This card belongs to another server.", ephemeral=True)
                return
            if card["guild_id"] == 0 and guild_id != 0:
                await db.execute(
                    "UPDATE events SET guild_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (guild_id, card["event_id"]),
                )

            if is_admin_member(interaction):
                await self._send_assignee_selector(interaction, db, card)
                await db.commit()
                return

            if card["status"] != "running":
                await interaction.response.send_message("This event is not running.", ephemeral=True)
                return

            user = await resolve_user(db, guild_id, interaction.user.id)
            if not user:
                await interaction.response.send_message("Register first with `/register`.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT 1 FROM event_players
                WHERE event_id = ? AND user_id = ?
                """,
                (card["event_id"], user["id"]),
            )
            if not await cursor.fetchone():
                await interaction.response.send_message("Join the event first with `/play`.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT status FROM plays
                WHERE card_id = ? AND user_id = ?
                """,
                (card_id, user["id"]),
            )
            play = await cursor.fetchone()
            if play:
                embed = challenge_embed(
                    card["event_name"],
                    card["category"],
                    card["value"],
                    card["task"],
                    play["status"],
                )
                await interaction.response.send_message(embed=embed, ephemeral=True)
                return

            embed = challenge_embed(
                card["event_name"],
                card["category"],
                card["value"],
                card["task"],
            )
            await interaction.response.send_message(
                embed=embed,
                view=submit_view(card_id, interaction.user.id),
                ephemeral=True,
            )

    async def _handle_submit(
        self,
        interaction: discord.Interaction,
        card_id: int,
        discord_id: int,
    ) -> None:
        if interaction.user.id != discord_id:
            await interaction.response.send_message("That submission button is not yours.", ephemeral=True)
            return

        guild_id = guild_scope_id(interaction.guild_id)
        async with db_connect() as db:
            card = await self._card_with_event(db, card_id)
            if not card or card["status"] != "running":
                await interaction.response.send_message("This card is not available.", ephemeral=True)
                return

            user = await resolve_user(db, guild_id, interaction.user.id)
            if not user:
                await interaction.response.send_message("Register first with `/register`.", ephemeral=True)
                return

            cursor = await db.execute(
                """
                SELECT 1 FROM event_players
                WHERE event_id = ? AND user_id = ?
                """,
                (card["event_id"], user["id"]),
            )
            if not await cursor.fetchone():
                await interaction.response.send_message("Join the event first with `/play`.", ephemeral=True)
                return

            try:
                await db.execute(
                    """
                    INSERT INTO plays (event_id, user_id, card_id, status, points_awarded)
                    VALUES (?, ?, ?, 'pending', 0)
                    """,
                    (card["event_id"], user["id"], card_id),
                )
                await db.commit()
                message = "Submitted for admin review."
            except aiosqlite.IntegrityError:
                message = "This card has already been submitted or scored."

        await interaction.response.send_message(message, ephemeral=True)

    async def _handle_score(
        self,
        interaction: discord.Interaction,
        status: str,
        card_id: int,
        user_id: int,
    ) -> None:
        if not is_admin_member(interaction):
            await interaction.response.send_message("Only admins can score cards.", ephemeral=True)
            return

        async with db_connect() as db:
            card = await self._card_with_event(db, card_id)
            cursor = await db.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            user = await cursor.fetchone()
            if not card or not user:
                await interaction.response.send_message("Card or player not found.", ephemeral=True)
                return

            points = self._points_for_status(status, card["value"])
            cursor = await db.execute(
                "SELECT id, points_awarded FROM plays WHERE user_id = ? AND card_id = ?",
                (user_id, card_id),
            )
            play = await cursor.fetchone()
            old_points = play["points_awarded"] if play else 0
            delta = points - old_points

            if play:
                await db.execute(
                    """
                    UPDATE plays
                    SET status = ?, points_awarded = ?, decided_by_discord_id = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (status, points, interaction.user.id, play["id"]),
                )
            else:
                await db.execute(
                    """
                    INSERT INTO plays
                        (event_id, user_id, card_id, status, points_awarded, decided_by_discord_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (card["event_id"], user_id, card_id, status, points, interaction.user.id),
                )

            if delta:
                await db.execute(
                    """
                    UPDATE users
                    SET points = MAX(points + ?, 0), updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (delta, user_id),
                )
            await db.commit()

        embed = discord.Embed(
            title="Score Saved",
            description=(
                f"**{user['username']}** · {status_chip(status)} · "
                f"`{points}` points"
            ),
            color=0x22C55E if points else 0xEF4444,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _handle_assign(self, interaction: discord.Interaction, card_id: int) -> None:
        if not is_admin_member(interaction):
            await interaction.response.send_message("Only admins can assign cards.", ephemeral=True)
            return

        selected_user_id = int((interaction.data or {}).get("values", ["0"])[0])
        await self._send_score_card(interaction, card_id, selected_user_id)

    async def _handle_category(self, interaction: discord.Interaction, event_id: int) -> None:
        values = (interaction.data or {}).get("values", [])
        if not values:
            await interaction.response.send_message("No category selected.", ephemeral=True)
            return

        category_index = int(values[0])
        async with db_connect() as db:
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
            if category_index >= len(categories):
                await interaction.response.send_message("Category not found.", ephemeral=True)
                return

            category = categories[category_index]
            cursor = await db.execute(
                """
                SELECT id, value FROM cards
                WHERE event_id = ? AND category = ? COLLATE NOCASE
                ORDER BY value
                LIMIT 25
                """,
                (event_id, category),
            )
            cards = [dict(row) for row in await cursor.fetchall()]

        embed = discord.Embed(
            title=f"Category · {category}",
            description="Choose a point tier.",
            color=0x2563EB,
        )
        await interaction.response.send_message(
            embed=embed,
            view=category_view(cards),
            ephemeral=True,
        )

    async def _handle_review(self, interaction: discord.Interaction) -> None:
        if not is_admin_member(interaction):
            await interaction.response.send_message("Only admins can review submissions.", ephemeral=True)
            return

        values = (interaction.data or {}).get("values", [])
        if not values:
            await interaction.response.send_message("No submission selected.", ephemeral=True)
            return
        card_id, user_id = (int(part) for part in values[0].split(":"))
        await self._send_score_card(interaction, card_id, user_id)

    async def _send_assignee_selector(
        self,
        interaction: discord.Interaction,
        db,
        card,
    ) -> None:
        cursor = await db.execute(
            """
            SELECT u.id, u.username, COALESCE(p.status, 'not submitted') AS play_status
            FROM event_players ep
            JOIN users u ON u.id = ep.user_id
            LEFT JOIN plays p ON p.user_id = u.id AND p.card_id = ?
            WHERE ep.event_id = ?
            ORDER BY p.status = 'pending' DESC, u.username
            LIMIT 25
            """,
            (card["id"], card["event_id"]),
        )
        players = await cursor.fetchall()
        if not players:
            await interaction.response.send_message(
                "No players have joined this event yet.",
                ephemeral=True,
            )
            return

        view = View(timeout=300)
        view.add_item(
            Select(
                placeholder="Choose a player to review",
                custom_id=f"sj:assign:{card['id']}",
                options=[
                    SelectOption(
                        label=trim(row["username"], 80),
                        value=str(row["id"]),
                        description=trim(row["play_status"], 100),
                        emoji="🕒" if row["play_status"] == "pending" else "👤",
                    )
                    for row in players
                ],
            )
        )
        embed = challenge_embed(
            card["event_name"],
            card["category"],
            card["value"],
            card["task"],
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def _send_score_card(
        self,
        interaction: discord.Interaction,
        card_id: int,
        user_id: int,
    ) -> None:
        async with db_connect() as db:
            cursor = await db.execute(
                """
                SELECT
                    c.id, c.category, c.value, c.task,
                    e.name AS event_name,
                    u.username,
                    COALESCE(p.status, 'pending') AS play_status
                FROM cards c
                JOIN events e ON e.id = c.event_id
                JOIN users u ON u.id = ?
                LEFT JOIN plays p ON p.user_id = u.id AND p.card_id = c.id
                WHERE c.id = ?
                """,
                (user_id, card_id),
            )
            row = await cursor.fetchone()

        if not row:
            await interaction.response.send_message("Card or player not found.", ephemeral=True)
            return

        embed = challenge_embed(
            row["event_name"],
            row["category"],
            row["value"],
            row["task"],
            row["play_status"],
            row["username"],
        )
        await interaction.response.send_message(
            embed=embed,
            view=score_view(card_id, user_id),
            ephemeral=True,
        )

    async def _card_with_event(self, db, card_id: int):
        cursor = await db.execute(
            """
            SELECT
                c.id, c.event_id, c.category, c.value, c.task,
                e.name AS event_name, e.status, e.guild_id
            FROM cards c
            JOIN events e ON e.id = c.event_id
            WHERE c.id = ?
            """,
            (card_id,),
        )
        return await cursor.fetchone()

    def _points_for_status(self, status: str, value: int) -> int:
        if status == "success":
            return value
        if status == "reappointment":
            return value // 2
        return 0


async def setup(bot):
    await bot.add_cog(GameCog(bot))
