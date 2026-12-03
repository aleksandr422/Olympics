import json
import logging
import os
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "recipient.json"
TEMPLATE_FILE = ROOT / "template.jpg"
TZ = ZoneInfo("Asia/Tbilisi")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# Telegram Bot API URLs include the bot token, so suppress HTTP request logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


def get_recipient() -> int | None:
    try:
        return int(json.loads(STATE_FILE.read_text(encoding="utf-8"))["chat_id"])
    except FileNotFoundError:
        return None


def set_recipient(chat_id: int) -> None:
    STATE_FILE.write_text(json.dumps({"chat_id": chat_id}), encoding="utf-8")


def make_image(for_date):
    image = Image.open(TEMPLATE_FILE).convert("RGB")
    draw = ImageDraw.Draw(image)
    # Cover only the existing blue date line, then redraw it in the same location.
    draw.rectangle((25, 559, 350, 601), fill="white")
    font_candidates = (
        "arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    )
    font = None
    for font_path in font_candidates:
        try:
            font = ImageFont.truetype(font_path, 30)
            break
        except OSError:
            continue
    if font is None:
        raise RuntimeError("No compatible TrueType font found")
    label = f"{for_date.day} {for_date.strftime('%B')}, 12:00"
    draw.text((30, 562), label, font=font, fill=(31, 100, 203))
    output = DATA_DIR / "daily-image.jpg"
    image.save(output, quality=95)
    return output


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    current = get_recipient()
    if current is None:
        set_recipient(chat_id)
        await update.effective_message.reply_text(
            "Готово! Вы зарегистрированы получателем ежедневной картинки в 09:00 по Тбилиси."
        )
    elif current == chat_id:
        await update.effective_message.reply_text(
            "Вы уже получаете ежедневную картинку в 09:00 по Тбилиси. Команда /give отправит картинку сразу."
        )
    else:
        await update.effective_message.reply_text("Получатель уже зарегистрирован.")


async def send_daily(context: ContextTypes.DEFAULT_TYPE):
    chat_id = get_recipient()
    if chat_id is None:
        log.info("No recipient has sent /start yet; skipping scheduled send")
        return
    tomorrow = datetime.now(TZ).date() + timedelta(days=1)
    image_path = make_image(tomorrow)
    try:
        with image_path.open("rb") as photo:
            await context.bot.send_photo(chat_id=chat_id, photo=photo)
        log.info("Sent image for %s", tomorrow.isoformat())
    except Exception:
        log.exception("Daily image send failed")
        raise


async def send_test(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.id != get_recipient():
        await update.effective_message.reply_text("Эта команда доступна только зарегистрированному получателю.")
        return
    await send_daily(context)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in your .env file")
    if not TEMPLATE_FILE.exists():
        raise SystemExit(f"Template image not found: {TEMPLATE_FILE}")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("send", send_test))
    app.add_handler(CommandHandler("give", send_test))
    app.job_queue.run_daily(send_daily, time=time(hour=9, minute=0, tzinfo=TZ), name="daily-image")
    log.info("Bot running; daily send is scheduled for 09:00 Asia/Tbilisi")
    app.run_polling()


if __name__ == "__main__":
    main()
