from __future__ import annotations

import discord
from discord import SelectOption
from discord.ui import Button, Select, View


COLORS = {
    "brand": 0x2563EB,
    "gold": 0xF59E0B,
    "success": 0x22C55E,
    "danger": 0xEF4444,
    "ink": 0x111827,
}

CATEGORY_EMOJIS = ["💼", "🎯", "📞", "🤝", "📈", "🧠", "⚡", "🏁", "💬", "✨"]
STATUS_LABELS = {
    "setup": "Setup",
    "running": "Live",
    "ended": "Ended",
    "pending": "Pending review",
    "success": "Closed",
    "reappointment": "Half credit",
    "fail": "No credit",
}


def status_chip(status: str) -> str:
    icons = {
        "setup": "🛠️",
        "running": "🟢",
        "ended": "⚫",
        "pending": "🕒",
        "success": "✅",
        "reappointment": "🌗",
        "fail": "❌",
    }
    return f"{icons.get(status, '•')} {STATUS_LABELS.get(status, status.title())}"


def trim(value: str, limit: int) -> str:
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"


def card_code(category: str, used: set[str] | None = None) -> str:
    used = used or set()
    letters = "".join(ch for ch in category.upper() if ch.isalnum())
    if not letters:
        letters = "CARD"
    for size in range(1, min(5, len(letters)) + 1):
        code = letters[:size]
        if code not in used:
            used.add(code)
            return code
    suffix = 2
    while f"{letters[:3]}{suffix}" in used:
        suffix += 1
    code = f"{letters[:3]}{suffix}"
    used.add(code)
    return code


def event_embed(
    event_name: str,
    status: str,
    player_count: int,
    card_count: int,
    categories: list[str],
    values: list[int],
    pending_count: int = 0,
) -> discord.Embed:
    embed = discord.Embed(
        title=f"Sales Jeopardy · {event_name}",
        description=(
            f"{status_chip(status)}  |  **{player_count}** players  |  "
            f"**{card_count}** cards  |  **{pending_count}** pending reviews"
        ),
        color=COLORS["brand"] if status == "running" else COLORS["gold"],
    )
    if categories:
        codes: set[str] = set()
        rows = []
        for index, category in enumerate(categories[:10]):
            emoji = CATEGORY_EMOJIS[index % len(CATEGORY_EMOJIS)]
            rows.append(f"{emoji} **{card_code(category, codes)}** · {trim(category, 42)}")
        if len(categories) > 10:
            rows.append(f"+ {len(categories) - 10} more categories")
        embed.add_field(name="Categories", value="\n".join(rows), inline=False)

    if values:
        value_line = "  ".join(f"`{value}`" for value in values[:10])
        if len(values) > 10:
            value_line += f"  `+{len(values) - 10}`"
        embed.add_field(name="Point Tiers", value=value_line, inline=False)

    embed.set_footer(text="Pick a card, submit your work, then admins review and award points.")
    return embed


def challenge_embed(
    event_name: str,
    category: str,
    value: int,
    task: str,
    status: str | None = None,
    assignee: str | None = None,
) -> discord.Embed:
    title = f"{category} · {value} points"
    embed = discord.Embed(title=title, description=task, color=COLORS["gold"])
    embed.add_field(name="Event", value=event_name, inline=True)
    embed.add_field(name="Card Value", value=f"`{value}`", inline=True)
    if assignee:
        embed.add_field(name="Player", value=assignee, inline=True)
    if status:
        embed.add_field(name="Status", value=status_chip(status), inline=True)
    embed.set_footer(text="Admins can award full credit, half credit, or no credit.")
    return embed


def leaderboard_embed(title: str, rows: list[tuple[str, int]]) -> discord.Embed:
    embed = discord.Embed(title=title, color=COLORS["success"])
    if not rows:
        embed.description = "No scores yet."
        return embed

    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for index, (username, points) in enumerate(rows, 1):
        prefix = medals[index - 1] if index <= len(medals) else f"`{index}`"
        lines.append(f"{prefix} **{username}** · `{points}` pts")
    embed.description = "\n".join(lines)
    return embed


def app_info_embed() -> discord.Embed:
    embed = discord.Embed(
        title="Sales Jeopardy Bot",
        description=(
            "A Discord slash-command game for sales practice. Admins build a board "
            "of challenge cards, players submit completed work, and admins award "
            "full, half, or no credit."
        ),
        color=COLORS["brand"],
    )
    embed.add_field(
        name="How It Works",
        value="\n".join(
            [
                "1. Admins add cards with `/setup` and start the board with `/run`.",
                "2. Players create profiles with `/register`, join with `/play`, then pick cards from the board.",
                "3. A card shows the task privately; the player presses Submit when it is ready for review.",
                "4. Admins use `/review` or click a card to score full credit, half credit, or no credit.",
                "5. Scores appear in `/leaderboard`; admins can `/end` or `/reset` an event.",
            ]
        ),
        inline=False,
    )
    embed.add_field(
        name="Set It Up",
        value="\n".join(
            [
                "1. Create a Discord application, add a bot, and invite it with `bot` plus `applications.commands` scopes.",
                "2. Install Python dependencies with `pip install -r requirements.txt`.",
                "3. Copy `.env.example` to `.env`, set `DISCORD_TOKEN`, and optionally set `ADMIN_IDS`, `DEV_GUILD_ID`, and `DATABASE_PATH`.",
                "4. Run `python main.py`. Use `DEV_GUILD_ID` for instant test-server command sync; leave it blank for global sync.",
            ]
        ),
        inline=False,
    )
    embed.add_field(
        name="Player Commands",
        value="`/info`, `/register`, `/events`, `/play`, `/profile`, `/leaderboard`",
        inline=False,
    )
    embed.add_field(
        name="Admin Commands",
        value="`/setup`, `/info event_name:<event>`, `/run`, `/review`, `/end`, `/reset`",
        inline=False,
    )
    embed.add_field(
        name="Data And Secrets",
        value=(
            "Game data lives in SQLite at `DATABASE_PATH` and secrets are read from "
            "environment variables. Keep `.env` and database files out of git; rotate "
            "any Discord token that was ever shared."
        ),
        inline=False,
    )
    return embed


def info_embed(event_name: str, status: str, players: int, cards: int, pending: int) -> discord.Embed:
    embed = discord.Embed(title=f"Event Control · {event_name}", color=COLORS["ink"])
    embed.add_field(name="Status", value=status_chip(status), inline=True)
    embed.add_field(name="Players", value=str(players), inline=True)
    embed.add_field(name="Cards", value=str(cards), inline=True)
    embed.add_field(name="Pending Reviews", value=str(pending), inline=True)
    return embed


def score_view(card_id: int, user_id: int) -> View:
    view = View(timeout=300)
    view.add_item(
        Button(
            label="Full",
            style=discord.ButtonStyle.success,
            emoji="✅",
            custom_id=f"sj:score:success:{card_id}:{user_id}",
        )
    )
    view.add_item(
        Button(
            label="Half",
            style=discord.ButtonStyle.primary,
            emoji="🌗",
            custom_id=f"sj:score:reappointment:{card_id}:{user_id}",
        )
    )
    view.add_item(
        Button(
            label="None",
            style=discord.ButtonStyle.danger,
            emoji="❌",
            custom_id=f"sj:score:fail:{card_id}:{user_id}",
        )
    )
    return view


def submit_view(card_id: int, discord_id: int) -> View:
    view = View(timeout=300)
    view.add_item(
        Button(
            label="Submit",
            style=discord.ButtonStyle.success,
            emoji="📨",
            custom_id=f"sj:submit:{card_id}:{discord_id}",
        )
    )
    return view


def board_view(event_id: int, cards: list[dict], categories: list[str], values: list[int]) -> View:
    view = View(timeout=None)
    used_codes: set[str] = set()
    category_codes = {category: card_code(category, used_codes) for category in categories}
    card_lookup = {(card["category"], card["value"]): card["id"] for card in cards}

    show_full_board = len(categories) <= 5 and len(values) <= 5 and len(cards) <= 25
    if show_full_board:
        for row, value in enumerate(values):
            for category in categories:
                card_id = card_lookup.get((category, value))
                if not card_id:
                    continue
                view.add_item(
                    Button(
                        label=f"{category_codes[category]} {value}",
                        style=discord.ButtonStyle.secondary,
                        custom_id=f"sj:card:{card_id}",
                        row=row,
                    )
                )
        return view

    if categories:
        options = [
            SelectOption(
                label=trim(category, 80),
                value=str(index),
                description=f"Browse {trim(category, 70)} cards",
                emoji=CATEGORY_EMOJIS[index % len(CATEGORY_EMOJIS)],
            )
            for index, category in enumerate(categories[:25])
        ]
        view.add_item(
            Select(
                placeholder="Browse by category",
                options=options,
                custom_id=f"sj:category:{event_id}",
            )
        )
    return view


def category_view(cards: list[dict]) -> View:
    view = View(timeout=300)
    for index, card in enumerate(cards[:25]):
        view.add_item(
            Button(
                label=f"{card['value']} pts",
                style=discord.ButtonStyle.secondary,
                custom_id=f"sj:card:{card['id']}",
                row=index // 5,
            )
        )
    return view
