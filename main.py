import calendar
import io
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "state.json"
COMMAND_LOG = DATA_DIR / "commands.jsonl"
TEMPLATE_FILE = ROOT / "template.jpg"
FONT_FILE = ROOT / "assets" / "Arimo[wght].ttf"
TZ = ZoneInfo("Asia/Tbilisi")
TOKEN_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")
MONTHS_RU = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("daily_image_bot")


class TelegramError(Exception):
    def __init__(self, message: str, error_code: int | None = None):
        super().__init__(TOKEN_RE.sub("<TOKEN>", message))
        self.error_code = error_code


def initial_state() -> dict:
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(state, dict):
                state.setdefault("subscribers", [])
                state.setdefault("update_offset", 0)
                state.setdefault("last_daily_date", "")
                return state
        except (OSError, json.JSONDecodeError):
            log.exception("State file could not be read; starting with empty state")

    # Migrate subscriber files created by earlier versions of the bot.
    old_list = DATA_DIR / "subscribers.json"
    old_single = DATA_DIR / "recipient.json"
    subscribers = []
    try:
        subscribers = [int(value) for value in json.loads(old_list.read_text(encoding="utf-8"))]
    except FileNotFoundError:
        try:
            subscribers = [int(json.loads(old_single.read_text(encoding="utf-8"))["chat_id"])]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            log.exception("Old recipient file could not be migrated")
    except (OSError, ValueError, json.JSONDecodeError):
        log.exception("Old subscriber file could not be migrated")
    return {"subscribers": list(dict.fromkeys(subscribers)), "update_offset": 0, "last_daily_date": ""}


STATE = initial_state()


def save_state() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(STATE), encoding="utf-8")
    temporary.replace(STATE_FILE)


def log_command(user_id: int | None, command: str, selected_date: str | None = None) -> None:
    entry = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id,
        "command": command,
    }
    if selected_date:
        entry["selected_date"] = selected_date
    with COMMAND_LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def api_call(token: str, method: str, payload: dict | None = None) -> dict | list:
    body = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    timeout = max(20, int((payload or {}).get("timeout", 0)) + 10)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            details = json.loads(error.read().decode("utf-8"))
        except (ValueError, OSError):
            details = {}
        raise TelegramError(details.get("description", "Telegram HTTP request failed"), details.get("error_code", error.code)) from None
    except urllib.error.URLError as error:
        raise TelegramError(f"Telegram connection failed: {error.reason}") from None
    if not result.get("ok"):
        raise TelegramError(result.get("description", "Telegram request failed"), result.get("error_code"))
    return result["result"]


def send_photo(token: str, chat_id: int, image: bytes, filename: str) -> None:
    boundary = "----DailyImageBotBoundary7MA4YWxkTrZu0gW"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{filename}\"\r\n"
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode("utf-8") + image + f"\r\n--{boundary}--\r\n".encode("ascii")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            details = json.loads(error.read().decode("utf-8"))
        except (ValueError, OSError):
            details = {}
        raise TelegramError(details.get("description", "Telegram rejected the image"), details.get("error_code", error.code)) from None
    except urllib.error.URLError as error:
        raise TelegramError(f"Telegram connection failed: {error.reason}") from None
    if not result.get("ok"):
        raise TelegramError(result.get("description", "Telegram rejected the image"), result.get("error_code"))


def make_image(for_date: date) -> bytes:
    with Image.open(TEMPLATE_FILE) as source:
        image = source.convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.rectangle((25, 559, 350, 601), fill="white")
    # Bundle an Arial-compatible font so the output looks the same on Railway and Windows.
    try:
        font = ImageFont.truetype(str(FONT_FILE), 30)
        font.set_variation_by_name("Regular")
    except (OSError, ValueError):
        log.warning("Bundled Arimo font unavailable; using Pillow's built-in font")
        font = ImageFont.load_default(size=30)
    label = f"{for_date.day} {for_date.strftime('%B')}, 12:00"
    draw.text((30, 562), label, font=font, fill=(31, 100, 203))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=95)
    return output.getvalue()


def calendar_markup(year: int, month: int) -> dict:
    first = date(year, month, 1)
    previous = (first - timedelta(days=1)).replace(day=1)
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    rows = [[
        {"text": "‹", "callback_data": f"give:month:{previous:%Y-%m}"},
        {"text": f"{MONTHS_RU[month - 1].capitalize()} {year}", "callback_data": "give:noop:0"},
        {"text": "›", "callback_data": f"give:month:{following:%Y-%m}"},
    ]]
    rows.append([{"text": day, "callback_data": "give:noop:0"} for day in ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")])
    for week in calendar.monthcalendar(year, month):
        rows.append([
            {
                "text": str(day) if day else "·",
                "callback_data": f"give:day:{year:04d}-{month:02d}-{day:02d}" if day else "give:noop:0",
            }
            for day in week
        ])
    return {"inline_keyboard": rows}


def send_text(token: str, chat_id: int, text: str, reply_markup: dict | None = None) -> None:
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    api_call(token, "sendMessage", payload)


def add_subscriber(chat_id: int) -> bool:
    subscribers = STATE["subscribers"]
    if chat_id in subscribers:
        return False
    subscribers.append(chat_id)
    save_state()
    return True


def remove_subscriber(chat_id: int) -> bool:
    subscribers = STATE["subscribers"]
    if chat_id not in subscribers:
        return False
    subscribers.remove(chat_id)
    save_state()
    return True


def send_daily(token: str, today: date) -> None:
    subscribers = list(STATE["subscribers"])
    if not subscribers:
        STATE["last_daily_date"] = today.isoformat()
        save_state()
        log.info("No subscribers for today's daily send")
        return
    tomorrow = today + timedelta(days=1)
    image = make_image(tomorrow)
    STATE["last_daily_date"] = today.isoformat()
    save_state()
    for chat_id in subscribers:
        try:
            send_photo(token, chat_id, image, f"image-{tomorrow.isoformat()}.jpg")
            log.info("Sent daily image for %s", tomorrow.isoformat())
        except TelegramError as error:
            log.error("Daily send failed (Telegram error %s): %s", error.error_code, error)
            if error.error_code == 403:
                remove_subscriber(chat_id)


def answer_callback(token: str, callback_id: str) -> None:
    api_call(token, "answerCallbackQuery", {"callback_query_id": callback_id})


def handle_callback(token: str, callback: dict) -> None:
    callback_id = callback.get("id")
    data = (callback.get("data") or "").split(":")
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")
    user_id = (callback.get("from") or {}).get("id")
    try:
        if callback_id:
            answer_callback(token, callback_id)
        if len(data) < 3 or data[0] != "give" or data[1] == "noop":
            return
        if data[1] == "month":
            year, month = map(int, data[2].split("-"))
            api_call(token, "editMessageReplyMarkup", {
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": calendar_markup(year, month),
            })
            return
        if data[1] != "day":
            return
        selected = date.fromisoformat(data[2])
        log_command(user_id, "/give_day", selected.isoformat())
        api_call(token, "editMessageText", {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": f"Готовлю картинку на {selected.day} {MONTHS_RU[selected.month - 1]}…",
        })
        send_photo(token, chat_id, make_image(selected), f"image-{selected.isoformat()}.jpg")
        log.info("Sent requested image for %s", selected.isoformat())
    except (TelegramError, ValueError) as error:
        log.error("Calendar action failed: %s", error)
        if chat_id:
            try:
                send_text(token, chat_id, "Не получилось отправить картинку. Попробуйте ещё раз через /give.")
            except TelegramError as send_error:
                log.error("Could not send error message (Telegram error %s)", send_error.error_code)


def handle_message(token: str, message: dict) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()
    if not chat_id or not text.startswith("/"):
        return
    command = text.split(maxsplit=1)[0].split("@")[0].lower()
    if command not in ("/start", "/stop", "/give"):
        return
    log_command(user_id, command)
    if command == "/start":
        added = add_subscriber(chat_id)
        answer = (
            "Вы подписались на ежедневные картинки в 09:00 по Тбилиси. /give открывает календарь, /stop отменяет подписку."
            if added else
            "Вы уже подписаны на ежедневные картинки в 09:00 по Тбилиси. /give открывает календарь, /stop отменяет подписку."
        )
        send_text(token, chat_id, answer)
    elif command == "/stop":
        removed = remove_subscriber(chat_id)
        send_text(token, chat_id, "Вы отписались от ежедневной рассылки." if removed else "Вы не были подписаны на ежедневную рассылку.")
    else:
        today = datetime.now(TZ).date()
        send_text(token, chat_id, "Выберите дату для картинки:", calendar_markup(today.year, today.month))


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    # Load .env locally without adding a runtime dependency. Railway variables take precedence.
    local_env = ROOT / ".env"
    if local_env.is_file() and not token:
        for line in local_env.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "TELEGRAM_BOT_TOKEN":
                token = value.strip().strip("\"'")
                break
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in Railway Variables or a local .env file")
    if not TEMPLATE_FILE.is_file():
        raise SystemExit(f"Template image not found: {TEMPLATE_FILE.name}")

    try:
        api_call(token, "deleteWebhook", {"drop_pending_updates": False})
        api_call(token, "setMyCommands", {"commands": [
            {"command": "start", "description": "Подписаться на ежедневные картинки"},
            {"command": "give", "description": "Выбрать дату и получить картинку"},
            {"command": "stop", "description": "Отключить ежедневную рассылку"},
        ]})
    except TelegramError as error:
        raise SystemExit(f"Telegram setup failed: {error}") from None

    offset = int(STATE.get("update_offset", 0))
    log.info("Bot started; Tbilisi schedule is 09:00; subscribers=%s", len(STATE["subscribers"]))
    while True:
        now = datetime.now(TZ)
        if now.hour == 9 and STATE.get("last_daily_date") != now.date().isoformat():
            try:
                send_daily(token, now.date())
            except (TelegramError, OSError) as error:
                log.error("Daily job failed: %s", error)

        try:
            updates = api_call(token, "getUpdates", {
                "offset": offset,
                "timeout": 10,
                "allowed_updates": ["message", "callback_query"],
            })
            for update in updates:
                try:
                    if "message" in update:
                        handle_message(token, update["message"])
                    elif "callback_query" in update:
                        handle_callback(token, update["callback_query"])
                except (TelegramError, OSError, ValueError) as error:
                    log.error("Update handling failed: %s", error)
                offset = update["update_id"] + 1
                STATE["update_offset"] = offset
                save_state()
        except TelegramError as error:
            if error.error_code == 409:
                log.error("Another bot instance is polling this token; stop duplicate instances")
                time.sleep(10)
            else:
                log.error("Telegram polling failed (error %s): %s", error.error_code, error)
                time.sleep(5)
        except (OSError, ValueError) as error:
            log.error("Polling failed: %s", TOKEN_RE.sub("<TOKEN>", str(error)))
            time.sleep(5)


if __name__ == "__main__":
    main()
