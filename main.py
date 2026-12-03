import json
import logging
import os
import calendar
import io
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont
from telegram import BotCommand, BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "recipient.json"
TEMPLATE_FILE = ROOT / "template.jpg"
COMMAND_LOG = DATA_DIR / "commands.jsonl"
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


def record_command(update: Update, command: str, selected_date: str | None = None) -> None:
    user = update.effective_user
    entry = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "user_id": user.id if user else None,
        "command": command,
    }
    if selected_date:
        entry["selected_date"] = selected_date
    with COMMAND_LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


MONTHS_RU = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def calendar_markup(year: int, month: int) -> InlineKeyboardMarkup:
    current = datetime(year, month, 1).date()
    previous = (current - timedelta(days=1)).replace(day=1)
    next_month = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    rows = [[
        InlineKeyboardButton("‹", callback_data=f"give:month:{previous:%Y-%m}"),
        InlineKeyboardButton(f"{MONTHS_RU[month - 1].capitalize()} {year}", callback_data="give:noop:0"),
        InlineKeyboardButton("›", callback_data=f"give:month:{next_month:%Y-%m}"),
    ]]
    rows.append([InlineKeyboardButton(day, callback_data="give:noop:0") for day in ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")])
    for week in calendar.monthcalendar(year, month):
        rows.append([
            InlineKeyboardButton(str(day) if day else "·", callback_data=f"give:day:{year:04d}-{month:02d}-{day:02d}" if day else "give:noop:0")
            for day in week
        ])
    return InlineKeyboardMarkup(rows)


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
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=95)
    return output.getvalue()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    record_command(update, "/start")
    chat_id = update.effective_chat.id
    current = get_recipient()
    if current is None:
        set_recipient(chat_id)
        await update.effective_message.reply_text(
            "Готово! Вы зарегистрированы получателем ежедневной картинки в 09:00 по Тбилиси. /give доступна всем и открывает календарь."
        )
    elif current == chat_id:
        await update.effective_message.reply_text(
            "Вы получаете ежедневную картинку в 09:00 по Тбилиси. Через /give можно запросить картинку на выбранную дату."
        )
    else:
        await update.effective_message.reply_text("Ежедневный получатель уже выбран. Команда /give доступна всем.")


async def send_daily(context: ContextTypes.DEFAULT_TYPE):
    chat_id = get_recipient()
    if chat_id is None:
        log.info("No recipient has sent /start yet; skipping scheduled send")
        return
    tomorrow = datetime.now(TZ).date() + timedelta(days=1)
    try:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(make_image(tomorrow), filename=f"image-{tomorrow.isoformat()}.jpg"),
        )
        log.info("Sent image for %s", tomorrow.isoformat())
    except Exception:
        log.exception("Daily image send failed")
        raise


async def give(update: Update, context: ContextTypes.DEFAULT_TYPE):
    record_command(update, "/give")
    if update.effective_chat.type != "private":
        await update.effective_message.reply_text("Откройте личный чат с ботом, чтобы выбрать дату.")
        return
    today = datetime.now(TZ).date()
    await update.effective_message.reply_text(
        "Выберите дату для картинки:",
        reply_markup=calendar_markup(today.year, today.month),
    )


async def give_calendar_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, value = query.data.removeprefix("give:").split(":", 1)
    record_command(update, f"/give_{action}", value if action == "day" else None)
    if action == "noop":
        return
    if action == "month":
        year, month = map(int, value.split("-"))
        await query.edit_message_reply_markup(reply_markup=calendar_markup(year, month))
        return
    selected = datetime.strptime(value, "%Y-%m-%d").date()
    await query.edit_message_text(f"Готовлю картинку на {selected.day} {MONTHS_RU[selected.month - 1]}…")
    try:
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=BufferedInputFile(make_image(selected), filename=f"image-{selected.isoformat()}.jpg"),
        )
        log.info("Sent requested image for %s to user %s", selected.isoformat(), query.from_user.id)
    except Exception:
        log.exception("Requested image send failed")
        await query.message.reply_text("Не получилось отправить картинку. Попробуйте ещё раз позже.")


async def setup_commands(application: Application):
    await application.bot.set_my_commands([
        BotCommand("start", "Запустить бота"),
        BotCommand("give", "Выбрать дату и получить картинку"),
    ])


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in your .env file")
    if not TEMPLATE_FILE.exists():
        raise SystemExit(f"Template image not found: {TEMPLATE_FILE}")
    app = Application.builder().token(token).post_init(setup_commands).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("give", give))
    app.add_handler(CallbackQueryHandler(give_calendar_callback, pattern=r"^give:"))
    app.job_queue.run_daily(send_daily, time=time(hour=9, minute=0, tzinfo=TZ), name="daily-image")
    log.info("Bot running; daily send is scheduled for 09:00 Asia/Tbilisi")
    app.run_polling()


if __name__ == "__main__":
    main()
