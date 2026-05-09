import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands

from config import DEV_GUILD_ID, TOKEN
from database import init_db


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("sales-jeopardy")

intents = discord.Intents.default()


class SalesJeopardyBot(commands.Bot):
    async def setup_hook(self) -> None:
        await init_db()
        await self._load_cogs()

        if DEV_GUILD_ID:
            guild = discord.Object(id=int(DEV_GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            logger.info("Synced %s slash commands to guild %s", len(synced), DEV_GUILD_ID)
        else:
            synced = await self.tree.sync()
            logger.info("Synced %s global slash commands", len(synced))

    async def _load_cogs(self) -> None:
        for filename in os.listdir("./cogs"):
            if filename.endswith(".py"):
                extension = f"cogs.{filename[:-3]}"
                await self.load_extension(extension)
                logger.info("Loaded %s", extension)


bot = SalesJeopardyBot(command_prefix="/", intents=intents)


@bot.event
async def on_ready() -> None:
    logger.info("Logged in as %s (%s)", bot.user, bot.user.id if bot.user else "unknown")


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    if isinstance(error, app_commands.CheckFailure):
        message = "You need admin access to use that command."
    else:
        logger.error(
            "Slash command failed",
            exc_info=(type(error), error, error.__traceback__),
        )
        message = "Something went sideways while running that command."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


async def main() -> None:
    if not TOKEN:
        raise RuntimeError("Set DISCORD_TOKEN before starting the bot.")
    await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
