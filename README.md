# Local daily Telegram image bot

This bot keeps the supplied screenshot as a template, replaces only the blue date line with tomorrow's date, and sends it daily at 09:00 Tbilisi time. It uses no image-generation API or ChatGPT OAuth: the requested operation is a fixed date replacement, which can be done locally without rewriting the rest of the screenshot.

## Run on Windows

1. Install Python 3.11 or newer.
2. Open PowerShell in this folder and run `py -m venv .venv`, then `\.venv\Scripts\Activate.ps1`.
3. Run `python -m pip install -r requirements.txt`.
4. Copy `.env.example` to `.env` and put the BotFather token in `TELEGRAM_BOT_TOKEN`.
5. Run `python -m dotenv run -- python main.py`.
6. Start a chat with your bot and send `/start`. The first chat to do this becomes the recipient. `/give` sends the image immediately, outside the daily schedule.

Keep the computer awake, connected to the internet, and the program running for daily delivery. The recipient is saved locally in `recipient.json` and is not committed to Git.

## Deploy to Railway

1. Put this folder in a private GitHub repository, or install the Railway CLI and deploy this folder with `railway init` followed by `railway up`.
2. Create a Railway service from the repository. Railway can start this Python project with `python main.py`.
3. In the service's Variables, add `TELEGRAM_BOT_TOKEN` with the token from BotFather and `DATA_DIR=/data`.
4. In the service's Volumes settings, add a volume mounted at `/data`. This keeps the first `/start` recipient registered across redeploys.
5. Deploy, open the service logs, and message the bot with `/start`. Use `/give` to trigger a manual delivery outside the schedule.

The `template.jpg` file is included in the deployment. Do not set this service as a Railway Cron Job: it needs to stay running to receive `/start` and deliver scheduled messages.
