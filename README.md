# Sales Jeopardy Discord Bot

A sales-training Jeopardy bot for Discord. Admins build event boards from sales challenge cards, players join live events, submit completed cards for review, and admins award full, half, or no credit.

## What It Is

- A Discord slash-command bot built with `discord.py`
- A SQLite-backed game system for events, cards, players, submissions, and leaderboards
- A sales practice workflow: set up cards, run a board, players submit work, admins review results

## Setup

1. Create a Discord application in the Discord Developer Portal.
2. Add a bot to that application, copy its token, and invite it to your server with the `bot` and `applications.commands` scopes.
3. Install dependencies: `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` or set the same environment variables in your host.
5. Set `DISCORD_TOKEN`. Optionally set comma-separated `ADMIN_IDS`, `DEV_GUILD_ID`, and `DATABASE_PATH`.
6. Run: `python main.py`

Use `DEV_GUILD_ID` while testing if you want slash commands to sync instantly to one server. Leave it blank for production/global command sync, which can take longer to appear in Discord.

The bot reads configuration from environment variables. Never commit `.env`, SQLite database files, or real Discord tokens. If a token was ever used in a shared place, rotate it in the Discord Developer Portal before publishing the repo.

## User Commands

- `/info`: Learn how the bot works and how to set it up
- `/register <username>`: Create or update your player profile
- `/events`: View available events
- `/play <event_name>`: Join a running event
- `/profile`: View your points and pending reviews
- `/leaderboard [event_name]`: View the server or event leaderboard

## Admin Commands

- `/setup <event_name> <category> <value> <task>`: Add or update a card
- `/info event_name:<event>`: View event status, card count, players, and pending reviews
- `/run <event_name>`: Start the event and post the board
- `/review <event_name>`: Score pending submissions
- `/end <event_name>`: End the event
- `/reset <event_name>`: Reset the event and remove its event scores

## Scale And Safety Upgrades

- Environment-based secrets instead of hardcoded bot tokens
- Guild-scoped events and users so servers do not share leaderboards by accident
- SQLite WAL mode, busy timeouts, foreign keys, and indexes for smoother concurrent interactions
- One play per user/card with point deltas, preventing duplicate scoring
- Admin-only scoring; players submit work for review instead of awarding themselves points
- Event autocomplete and polished embeds/buttons/selects for cleaner Discord UX

## Local Demo Data

Run `python setup_test_game.py` to create an `Alpha Test` event with 25 cards.
