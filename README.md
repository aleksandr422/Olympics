# Telegram daily image bot

The bot edits the date line in `template.jpg` and sends the resulting image. It does not use ChatGPT OAuth or an AI image API.

## Commands

- `/start` subscribes this chat to the daily image, sent at 09:00 Tbilisi time.
- `/stop` removes this chat from the daily mailing list.
- `/give` opens a calendar. Choose a day to receive an image immediately with that date.

Every private chat can subscribe independently. The bot saves its subscriber list, polling position, last daily-send date, and command history in `DATA_DIR`. Command history is JSONL in `commands.jsonl` and records UTC time, Telegram user ID, command, and selected date.

## Run locally on Windows

1. Install Python 3.11 or newer.
2. In PowerShell, run `py -m venv .venv`, then `.\.venv\Scripts\Activate.ps1`.
3. Run `python -m pip install -r requirements.txt`.
4. Copy `.env.example` to `.env` and set `TELEGRAM_BOT_TOKEN` to the token from BotFather.
5. Run `python main.py` and leave it running.
6. Open the bot in Telegram and send `/start`.

## Run on Railway

1. Deploy the `main` branch of this repository as a Python service. Start command: `python main.py`.
2. Add Railway variables `TELEGRAM_BOT_TOKEN` and `DATA_DIR=/data`.
3. Attach a Volume mounted at `/data` so subscriptions and command history survive redeploys.
4. Keep the service running with exactly one replica. Do not configure a Railway Cron job; scheduling is handled by the running process.
5. After deployment, each user sends `/start` to subscribe. `/give` works for any user who has opened the bot.

The previous `recipient.json` or `subscribers.json` is migrated automatically on the first run. Existing `/data/commands.jsonl` is preserved.
