import os
import json
import logging
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import httpx
from telegram import ChatPermissions, Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("stream-bot")

# ---------- Config ----------
BOT_TOKEN = os.environ["BOT_TOKEN"]
WORKER_URL = os.environ["WORKER_URL"].strip()
GROUP_ID = int(os.environ["GROUP_ID"])
ADMIN_IDS = [int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()]
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "30"))

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
STATE_FILE = DATA_DIR / "state.json"
SETTINGS_FILE = DATA_DIR / "settings.json"

# ---------- Keyword Links & Text Responses ----------
# برای هر کلمه کلیدی، یا "url" و "button_text" بذار (برای دکمه)
# یا "reply_text" بذار (برای جواب متنی ساده)
KEYWORD_CONFIG = [
    {
        "keywords": ["اپارات", "آپارات", "aparat"],
        "url": "https://www.aparat.com/hysnixi/live",
        "button_text": "📺 لینک اپارات"
    },
    {
        "keywords": ["اینستا", "اینستاگرام", "instagram"],
        "url": "https://instagram.com/hysnixi",
        "button_text": "📸 لینک اینستاگرام"
    },
    {
        "keywords": ["کیک", "kick"],
        "url": "https://kick.com/hysnixi",
        "button_text": "🎮 لینک کیک"
    },
    {
        "keywords": ["تلگرام", "telegram"],
        "url": "https://t.me/HysNixi",
        "button_text": "✈️ لینک تلگرام"
    },
    {
        "keywords": ["دیسکورد", "discord"],
        "url": "https://discord.gg/RkVkwgzYue",
        "button_text": "👾 لینک دیسکورد"
    },
    {
        "keywords": ["روبیکا", "rubika"],
        "url": "http://rubika.ir/Hysnixi",
        "button_text": "📱 لینک روبیکا"
    },
    {
        "keywords": ["پرتقال"],
        "reply_text": "برو از توت بگیر" # این یه جواب متنی ساده هست
    },
    {
        "keywords": ["روغن"],
        "reply_text": "برو از یاسین بگیر"
    }
]

# ---------- Settings & State Management ----------
def load_json(path: Path, default: dict) -> dict:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        log.warning("Could not load %s: %s", path, e)
    return default

def save_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        log.warning("Could not save %s: %s", path, e)

# Default Settings
DEFAULT_SETTINGS = {
    "caption": "لاااایوووووممممممم\nخوشحال میشم ببینمتون 🐈",
    "photo": "",
    "link_text": "✨ مشاهده‌ی لایو ✨",
    "link_url": "https://www.aparat.com/hysnixi/live"
}

settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
state = load_json(STATE_FILE, {"last_status": None})

# ---------- Permissions ----------
LOCKED_PERMS = ChatPermissions.no_permissions()

OPEN_PERMS = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
    can_invite_users=True,
    can_change_info=False,
    can_pin_messages=False,
)

# ---------- Worker polling ----------
async def fetch_status():
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            r = await client.get(WORKER_URL, headers={"Cache-Control": "no-cache"})
            r.raise_for_status()
            ctype = r.headers.get("content-type", "").lower()

            if "json" in ctype:
                data = r.json()
                for key in ("live", "isLive", "is_live", "is_streaming", "streaming", "status", "openLive", "active"):
                    if key in data:
                        v = data[key]
                        if isinstance(v, bool): return v
                        if isinstance(v, str): return v.strip().lower() in ("true", "1", "live", "yes", "on", "فعال")
                        if isinstance(v, (int, float)): return bool(v)
                bools = [v for v in data.values() if isinstance(v, bool)]
                if len(bools) == 1: return bools[0]
                return None

            text = r.text.strip().lower()
            if text in ("true", "1", "live", "yes", "on", "فعال"): return True
            if text in ("false", "0", "off", "no", "غیرفعال"): return False
            return None
    except Exception as e:
        log.warning("Worker fetch failed: %s", e)
        return None

# ---------- Action ----------
async def apply_state(app: Application, is_live: bool) -> None:
    bot = app.bot

    if is_live:
        log.info("LIVE=true -> closing group + sending announcement")
        try:
            await bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)
        except Exception as e:
            log.error(f"Failed to lock group. Error: {e}")

        caption = settings.get("caption", DEFAULT_SETTINGS["caption"])
        photo = settings.get("photo", DEFAULT_SETTINGS["photo"])
        link_text = settings.get("link_text", DEFAULT_SETTINGS["link_text"])
        link_url = settings.get("link_url", DEFAULT_SETTINGS["link_url"])

        keyboard = [[InlineKeyboardButton(link_text, url=link_url)]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        if photo:
            try:
                await bot.send_photo(chat_id=GROUP_ID, photo=photo, caption=caption, reply_markup=reply_markup)
            except Exception as e:
                log.warning("send_photo failed (%s); sending text only", e)
                await bot.send_message(chat_id=GROUP_ID, text=caption, reply_markup=reply_markup)
        else:
            await bot.send_message(chat_id=GROUP_ID, text=caption, reply_markup=reply_markup)

    else:
        log.info("LIVE=false -> reopening group")
        try:
            await bot.set_chat_permissions(chat_id=GROUP_ID, permissions=OPEN_PERMS)
        except Exception as e:
            log.error(f"Failed to open group. Error: {e}")

# ---------- Scheduled job ----------
async def poll_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    current = await fetch_status()
    if current is None: return

    prev = state.get("last_status")
    if prev == current: return

    try:
        await apply_state(context.application, current)
        state["last_status"] = current
        save_json(STATE_FILE, state)
        log.info("State transition: %s -> %s", prev, current)
    except Exception as e:
        log.exception("apply_state failed: %s", e)

# ---------- Handlers ----------
async def handle_keywords(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    text = update.message.text.lower()
    
    for config in KEYWORD_CONFIG:
        if any(keyword in text for keyword in config["keywords"]):
            # اگر برای این کلمه جواب متنی تعریف شده بود
            if "reply_text" in config:
                await update.message.reply_text(
                    config["reply_text"],
                    reply_to_message_id=update.message.message_id
                )
            # اگر برای این کلمه لینک و دکمه تعریف شده بود
            elif "url" in config and "button_text" in config:
                keyboard = [[InlineKeyboardButton(config["button_text"], url=config["url"])]]
                reply_markup = InlineKeyboardMarkup(keyboard)
                await update.message.reply_text(
                    "لینک مورد نظر شما:",
                    reply_markup=reply_markup,
                    reply_to_message_id=update.message.message_id
                )
            break # وقتی یکی رو پیدا کرد، دیگه بقیه رو چک نکن

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    live = await fetch_status()
    await update.effective_message.reply_text(
        f"📊 وضعیت زنده از ورکر: {live}\n📌 آخرین وضعیت ذخیره‌شده: {state.get('last_status')}"
    )

async def cmd_test(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await apply_state(context.application, True)
    await update.effective_message.reply_text("🧪 تست انجام شد: گروه بسته شد و پیام ارسال گردید.")

async def cmd_close(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    try:
        await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)
        await update.effective_message.reply_text("🔒 گروه بسته شد.")
    except Exception as e:
        await update.effective_message.reply_text(f"❌ خطا: {e}")

async def cmd_open(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    try:
        await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=OPEN_PERMS)
        await update.effective_message.reply_text("🔓 گروه باز شد.")
    except Exception as e:
        await update.effective_message.reply_text(f"❌ خطا: {e}")

async def cmd_set_caption(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    full_text = update.message.text
    parts = full_text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await update.effective_message.reply_text("❌ متن را وارد نکردید!\nبرای رفتن به خط بعد از Shift+Enter استفاده کنید.")
        return
    settings["caption"] = parts[1]
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text(f"✅ متن جدید ذخیره شد:\n\n{parts[1]}")

async def cmd_set_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    full_text = update.message.text
    parts = full_text.split(maxsplit=1)
    if len(parts) < 2:
        await update.effective_message.reply_text("❌ لینک را وارد نکردید!\n/set_link https://... [متن دکمه]")
        return
    link_parts = parts[1].split(maxsplit=1)
    url = link_parts[0]
    if not url.startswith("http"):
        await update.effective_message.reply_text("❌ لینک باید با http شروع شود.")
        return
    settings["link_url"] = url
    if len(link_parts) > 1:
        settings["link_text"] = link_parts[1]
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text(f"✅ دکمه لایو آپدیت شد.\nلینک: {url}\nمتن: {settings.get('link_text')}")

async def cmd_set_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await update.effective_message.reply_text("🖼 برای تغییر عکس، فقط هر عکسی رو توی همین چت بفرستید.")

async def handle_any_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    settings["photo"] = update.message.photo[-1].file_id
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text("✅ عکس جدید ذخیره شد.")

async def cmd_remove_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    settings["photo"] = ""
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text("🗑 عکس حذف شد.")

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "👋 سلام! من ربات مدیریت استریم هستم.\n\n"
        "🛠 **دستورات ادمین:**\n"
        "▪️ /test — تست پیام استریم و بستن گروه\n"
        "▪️ /close — بستن دستی گروه\n"
        "▪️ /open — باز کردن دستی گروه\n"
        "▪️ /status — وضعیت ورکر\n\n"
        "⚙️ **تنظیمات استریم:**\n"
        "▪️ /set_caption — تغییر متن پیام\n"
        "▪️ /set_link — تغییر لینک دکمه\n"
        "▪️ /set_photo — راهنمای عکس\n"
        "▪️ /remove_photo — حذف عکس"
    )

# ---------- Main ----------
def main() -> None:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("test", cmd_test))
    app.add_handler(CommandHandler("close", cmd_close))
    app.add_handler(CommandHandler("open", cmd_open))

    app.add_handler(CommandHandler("set_caption", cmd_set_caption))
    app.add_handler(CommandHandler("set_link", cmd_set_link))
    app.add_handler(CommandHandler("set_photo", cmd_set_photo))
    app.add_handler(CommandHandler("remove_photo", cmd_remove_photo))
    
    # Photo handler for admin
    app.add_handler(MessageHandler(filters.PHOTO & filters.ChatType.PRIVATE, handle_any_photo))
    
    # Keyword handler for group messages
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS, handle_keywords))

    app.job_queue.run_repeating(poll_job, interval=POLL_INTERVAL, first=5)

    log.info("Bot started. Polling %s every %ss", WORKER_URL, POLL_INTERVAL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
