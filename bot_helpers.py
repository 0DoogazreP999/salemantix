from __future__ import annotations

import discord

from config import ADMIN_IDS


def is_admin_member(interaction: discord.Interaction) -> bool:
    permissions = getattr(interaction.user, "guild_permissions", None)
    return interaction.user.id in ADMIN_IDS or bool(
        permissions and permissions.administrator
    )


def display_name(user: discord.abc.User) -> str:
    return getattr(user, "display_name", user.name)
