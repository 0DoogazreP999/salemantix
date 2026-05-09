from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
import shutil
from typing import Iterable

import aiosqlite

from config import DATABASE_PATH


SCHEMA_VERSION = 2


@asynccontextmanager
async def db_connect():
    db = await aiosqlite.connect(DATABASE_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    await db.execute("PRAGMA busy_timeout = 5000")
    try:
        yield db
    finally:
        await db.close()


async def init_db() -> None:
    async with db_connect() as db:
        await db.execute("PRAGMA journal_mode = WAL")
        await db.execute("PRAGMA synchronous = NORMAL")
        await _ensure_schema(db)
        await db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        await db.commit()


async def _ensure_schema(db: aiosqlite.Connection) -> None:
    if not await _table_exists(db, "users"):
        await _create_schema(db)
        await _create_indexes(db)
        return

    columns = {
        table: await _columns(db, table)
        for table in ("users", "events", "cards", "plays", "event_players")
        if await _table_exists(db, table)
    }
    needs_migration = (
        "guild_id" not in columns.get("users", set())
        or "guild_id" not in columns.get("events", set())
        or "event_id" not in columns.get("plays", set())
        or "points_awarded" not in columns.get("plays", set())
        or "joined_at" not in columns.get("event_players", set())
    )

    if needs_migration:
        await _migrate_legacy_schema(db)
    else:
        await _create_schema(db)

    await _create_indexes(db)


async def _create_schema(db: aiosqlite.Connection) -> None:
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL DEFAULT 0,
            discord_id INTEGER NOT NULL,
            username TEXT COLLATE NOCASE NOT NULL,
            password TEXT,
            points INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(guild_id, discord_id),
            UNIQUE(guild_id, username)
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL DEFAULT 0,
            name TEXT COLLATE NOCASE NOT NULL,
            status TEXT NOT NULL DEFAULT 'setup'
                CHECK(status IN ('setup', 'running', 'ended')),
            created_by_discord_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            category TEXT COLLATE NOCASE NOT NULL,
            value INTEGER NOT NULL CHECK(value > 0),
            task TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS plays (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            card_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'success', 'reappointment', 'fail')),
            points_awarded INTEGER NOT NULL DEFAULT 0,
            decided_by_discord_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE CASCADE,
            UNIQUE(user_id, card_id)
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS event_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE(event_id, user_id)
        )
        """
    )


async def _create_indexes(db: aiosqlite.Connection) -> None:
    statements = [
        "CREATE INDEX IF NOT EXISTS idx_users_guild_points ON users(guild_id, points DESC)",
        "CREATE INDEX IF NOT EXISTS idx_events_guild_status_name ON events(guild_id, status, name)",
        "CREATE INDEX IF NOT EXISTS idx_cards_event_category_value ON cards(event_id, category, value)",
        "CREATE INDEX IF NOT EXISTS idx_plays_event_status ON plays(event_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_plays_card_status ON plays(card_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_event_players_event ON event_players(event_id)",
    ]
    for statement in statements:
        await db.execute(statement)


async def _migrate_legacy_schema(db: aiosqlite.Connection) -> None:
    await _backup_database_file()
    table_names = [
        row["name"]
        for row in await (
            await db.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table'
                AND name IN ('users', 'events', 'cards', 'plays', 'event_players')
                """
            )
        ).fetchall()
    ]

    await db.execute("PRAGMA foreign_keys = OFF")
    for table in table_names:
        await db.execute(f"ALTER TABLE {table} RENAME TO {table}_legacy")

    await _create_schema(db)

    legacy_rows: dict[str, list[aiosqlite.Row]] = {}
    for table in table_names:
        cursor = await db.execute(f"SELECT * FROM {table}_legacy")
        legacy_rows[table] = await cursor.fetchall()

    for row in legacy_rows.get("users", []):
        await db.execute(
            """
            INSERT OR IGNORE INTO users
                (id, guild_id, discord_id, username, password, points)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                _row_get(row, "guild_id", 0) or 0,
                row["discord_id"],
                row["username"],
                _row_get(row, "password"),
                _row_get(row, "points", 0) or 0,
            ),
        )

    for row in legacy_rows.get("events", []):
        await db.execute(
            """
            INSERT INTO events
                (id, guild_id, name, status, created_by_discord_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                _row_get(row, "guild_id", 0) or 0,
                row["name"],
                _row_get(row, "status", "setup") or "setup",
                _row_get(row, "created_by_discord_id"),
            ),
        )

    for row in legacy_rows.get("cards", []):
        await db.execute(
            """
            INSERT INTO cards
                (id, event_id, category, value, task)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["id"], row["event_id"], row["category"], row["value"], row["task"]),
        )

    for row in legacy_rows.get("event_players", []):
        await db.execute(
            """
            INSERT OR IGNORE INTO event_players (id, event_id, user_id)
            VALUES (?, ?, ?)
            """,
            (row["id"], row["event_id"], row["user_id"]),
        )

    for row in legacy_rows.get("plays", []):
        card_id = row["card_id"]
        cursor = await db.execute("SELECT event_id, value FROM cards WHERE id = ?", (card_id,))
        card = await cursor.fetchone()
        if not card:
            continue

        status = _row_get(row, "status", "pending") or "pending"
        points_awarded = _points_for_status(status, card["value"])
        await db.execute(
            """
            INSERT OR IGNORE INTO plays
                (id, event_id, user_id, card_id, status, points_awarded)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                card["event_id"],
                row["user_id"],
                card_id,
                status,
                points_awarded,
            ),
        )

    for table in table_names:
        await db.execute(f"DROP TABLE IF EXISTS {table}_legacy")
    await db.execute("PRAGMA foreign_keys = ON")


async def _backup_database_file() -> None:
    path = Path(DATABASE_PATH)
    if not path.exists():
        return
    backup = path.with_suffix(path.suffix + ".pre_scale_upgrade.bak")
    if not backup.exists():
        shutil.copy2(path, backup)


def _row_get(row: aiosqlite.Row, key: str, default=None):
    return row[key] if key in row.keys() else default


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    cursor = await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )
    return await cursor.fetchone() is not None


async def _columns(db: aiosqlite.Connection, table: str) -> set[str]:
    cursor = await db.execute(f"PRAGMA table_info({table})")
    return {row["name"] for row in await cursor.fetchall()}


def guild_scope_id(guild_id: int | None) -> int:
    return guild_id or 0


async def resolve_event(
    db: aiosqlite.Connection,
    guild_id: int,
    event_name: str,
    statuses: Iterable[str] | None = None,
    adopt_legacy: bool = True,
) -> aiosqlite.Row | None:
    status_values = list(statuses or [])
    status_sql = ""
    params: list[object] = [event_name, guild_id]
    if guild_id != 0:
        params.append(0)
    if status_values:
        placeholders = ", ".join("?" for _ in status_values)
        status_sql = f" AND status IN ({placeholders})"
        params.extend(status_values)
    params.append(guild_id)

    guild_filter = "guild_id IN (?, ?)" if guild_id != 0 else "guild_id = ?"
    cursor = await db.execute(
        f"""
        SELECT * FROM events
        WHERE name = ? COLLATE NOCASE
        AND {guild_filter}
        {status_sql}
        ORDER BY CASE WHEN guild_id = ? THEN 0 ELSE 1 END, id DESC
        LIMIT 1
        """,
        tuple(params),
    )
    row = await cursor.fetchone()
    if row and adopt_legacy and guild_id != 0 and row["guild_id"] == 0:
        await db.execute(
            "UPDATE events SET guild_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (guild_id, row["id"]),
        )
    return row


async def resolve_user(
    db: aiosqlite.Connection,
    guild_id: int,
    discord_id: int,
    adopt_legacy: bool = True,
) -> aiosqlite.Row | None:
    params: list[object] = [discord_id, guild_id]
    if guild_id != 0:
        params.append(0)
    params.append(guild_id)

    guild_filter = "guild_id IN (?, ?)" if guild_id != 0 else "guild_id = ?"
    cursor = await db.execute(
        f"""
        SELECT * FROM users
        WHERE discord_id = ?
        AND {guild_filter}
        ORDER BY CASE WHEN guild_id = ? THEN 0 ELSE 1 END, id DESC
        LIMIT 1
        """,
        tuple(params),
    )
    row = await cursor.fetchone()
    if row and adopt_legacy and guild_id != 0 and row["guild_id"] == 0:
        try:
            await db.execute(
                "UPDATE users SET guild_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (guild_id, row["id"]),
            )
        except aiosqlite.IntegrityError:
            pass
    return row


def _points_for_status(status: str, value: int) -> int:
    if status == "success":
        return value
    if status == "reappointment":
        return value // 2
    return 0
