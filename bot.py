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
from telegram import ChatPermissions, Update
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
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as e:
        log.warning("Could not save %s: %s", path, e)


DEFAULT_SETTINGS = {
    "caption": os.environ.get("STREAM_CAPTION", "🔴 استریم شروع شد! بیا تو چنل"),
    "photo": os.environ.get("STREAM_PHOTO", ""),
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
        await bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)

        caption = settings.get("caption", DEFAULT_SETTINGS["caption"])
        photo = settings.get("photo", DEFAULT_SETTINGS["photo"])

        if photo:
            try:
                await bot.send_photo(chat_id=GROUP_ID, photo=photo, caption=caption)
            except Exception as e:
                log.warning("send_photo failed (%s); sending text only", e)
                await bot.send_message(chat_id=GROUP_ID, text=caption)
        else:
            await bot.send_message(chat_id=GROUP_ID, text=caption)

        log.info("Group locked and announcement sent.")
    else:
        log.info("LIVE=false -> reopening group")
        await bot.set_chat_permissions(chat_id=GROUP_ID, permissions=OPEN_PERMS)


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


# ---------- Admin helpers ----------
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    live = await fetch_status()
    await update.effective_message.reply_text(
        f"📊 وضعیت زنده از ورکر: {live}\n📌 آخرین وضعیت ذخیره‌شده: {state.get('last_status')}"
    )


async def cmd_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await poll_job(context)
    await update.effective_message.reply_text("✅ بررسی دستی وضعیت انجام شد.")


async def cmd_test(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await apply_state(context.application, True)
    await update.effective_message.reply_text("🧪 تست انجام شد: گروه بسته شد و پیام ارسال گردید.")


async def cmd_close(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)
    await update.effective_message.reply_text("🔒 گروه به صورت دستی بسته شد.")


async def cmd_open(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=OPEN_PERMS)
    await update.effective_message.reply_text("🔓 گروه به صورت دستی باز شد.")


async def cmd_set_caption(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    text = " ".join(context.args)
    
    if not text:
        await update.effective_message.reply_text(
            "❌ شما هیچ متنی وارد نکردید!\n\n"
            "📝 روش صحیح استفاده:\n"
            "`/set_caption این یک متن تستی است`\n\n"
            "💡 دقت کنید که بین دستور و متن، حتماً یک فاصله (Space) وجود داشته باشد."
        )
        return
    
    settings["caption"] = text
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text(f"✅ متن جدید با موفقیت ذخیره شد:\n\n📝 {text}")


async def cmd_set_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    
    # این بخش وقتی اجرا میشه که کاربر فقط تایپ کرده /set_photo (بدون عکس)
    await update.effective_message.reply_text(
        "🖼 **چگونه عکس را تغییر دهم؟**\n\n"
        "روش اول (ساده‌ترین راه):\n"
        "همین الان هر عکسی که می‌خوای رو توی همین چت بفرست. ربات خودش اون رو به عنوان عکس استریم ذخیره می‌کنه!\n\n"
        "روش دوم:\n"
        "عکس رو انتخاب کن، توی کپشن (زیرنویس) عکس بنویس `/set_photo` و بفرست.\n\n"
        "برای حذف عکس فعلی هم دستور `/remove_photo` رو بزن."
    )


# این تابع جدید هر عکسی که ادمین توی چت خصوصی بفرسته رو ذخیره می‌کنه (حتی بدون کپشن)
async def handle_any_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    
    # گرفتن بهترین کیفیت عکس
    photo_id = update.message.photo[-1].file_id
    settings["photo"] = photo_id
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text("✅ عکس جدید با موفقیت ذخیره شد. از این به بعد همراه با پیام استریم ارسال می‌شود.")


async def cmd_remove_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    settings["photo"] = ""
    save_json(SETTINGS_FILE, settings)
    await update.effective_message.reply_text("🗑 عکس حذف شد. از این به بعد هنگام استریم فقط متن ارسال می‌شود.")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "👋 سلام! من ربات مدیریت استریم هستم.\n\n"
        "🛠 **دستورات مدیریت:**\n"
        "▪️ /status — وضعیت فعلی ورکر\n"
        "▪️ /check — چک دستی وضعیت\n"
        "▪️ /test — تست بستن گروه + ارسال پیام\n"
        "▪️ /close — بستن دستی گروه\n"
        "▪️ /open — باز کردن دستی گروه\n\n"
        "⚙️ **تنظیمات پیام استریم:**\n"
        "▪️ /set_caption [متن] — تغییر متن پیام\n"
        "▪️ /set_photo — راهنمای تغییر عکس\n"
        "▪️ /remove_photo — حذف عکس\n\n"
        "💡 **نکته:** برای تغییر عکس، فقط کافیه هر عکسی رو توی همین چت بفرستی!"
    )


# ---------- Main ----------
def main() -> None:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("check", cmd_check))
    app.add_handler(CommandHandler("test", cmd_test))
    app.add_handler(CommandHandler("close", cmd_close))
    app.add_handler(CommandHandler("open", cmd_open))

    app.add_handler(CommandHandler("set_caption", cmd_set_caption))
    app.add_handler(CommandHandler("set_photo", cmd_set_photo))
    app.add_handler(CommandHandler("remove_photo", cmd_remove_photo))
    
    # ثبت هندلر جدید برای دریافت هر عکسی از ادمین در چت خصوصی
    app.add_handler(MessageHandler(filters.PHOTO & filters.ChatType.PRIVATE, handle_any_photo))

    app.job_queue.run_repeating(poll_job, interval=POLL_INTERVAL, first=5)

    log.info("Bot started. Polling %s every %ss", WORKER_URL, POLL_INTERVAL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
