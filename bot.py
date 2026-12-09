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
    CallbackQueryHandler,
    ChatMemberHandler,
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
CHANNEL_ID = os.environ.get("CHANNEL_ID", "").strip()
ADMIN_IDS = [int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()]
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "30"))

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
STATE_FILE = DATA_DIR / "state.json"
SETTINGS_FILE = DATA_DIR / "settings.json"

AWAITING_CHANGE = set()

# ---------- Keyword Configuration ----------
KEYWORD_CONFIG = [
    {"keywords": ["اپارات", "آپارات", "aparat"], "url": "https://www.aparat.com/hysnixi/live", "button_text": "📺 لینک اپارات"},
    {"keywords": ["اینستا", "اینستاگرام", "instagram"], "url": "https://instagram.com/hysnixi", "button_text": "📸 لینک اینستاگرام"},
    {"keywords": ["کیک", "kick"], "url": "https://kick.com/hysnixi", "button_text": "🎮 لینک کیک"},
    {"keywords": ["تلگرام", "telegram"], "url": "https://t.me/HysNixi", "button_text": "✈️ لینک تلگرام"},
    {"keywords": ["دیسکورد", "discord"], "url": "https://discord.gg/RkVkwgzYue", "button_text": "👾 لینک دیسکورد"},
    {"keywords": ["روبیکا", "rubika"], "url": "http://rubika.ir/Hysnixi", "button_text": "📱 لینک روبیکا"},
    {"keywords": ["پرتقال"], "reply_text": "برو از توت بگیر"},
    {"keywords": ["روغن"], "reply_text": "برو از یاسین بگیر"},
    {"keywords": ["نون"], "reply_text": "برو از رحیم بگیر"}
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

DEFAULT_SETTINGS = {
    "caption": "لاااایوووووممممممم\nخوشحال میشم ببینمتون 🐈",
    "photo": "",
    "link_text": "✨ مشاهده‌ی لایو ✨",
    "link_url": "https://www.aparat.com/hysnixi/live",
    "welcome_text": "سلام! به جمع ما خوش آمدی 🌟\nامیدوارم اوقات خوشی داشته باشی! 🍍" # متن پیش‌فرض خوش‌آمدگویی
}

settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
state = load_json(STATE_FILE, {"last_status": None})

# ---------- Permissions ----------
LOCKED_PERMS = ChatPermissions.no_permissions()

OPEN_PERMS = ChatPermissions(
    can_send_messages=True, can_send_audios=True, can_send_documents=True,
    can_send_photos=True, can_send_videos=True, can_send_video_notes=True,
    can_send_voice_notes=True, can_send_polls=True, can_send_other_messages=True,
    can_add_web_page_previews=True, can_invite_users=True,
    can_change_info=False, can_pin_messages=False,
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
        log.info("LIVE=true -> sending to channel, locking group & sending to group")
        
        caption = settings.get("caption", DEFAULT_SETTINGS["caption"])
        photo = settings.get("photo", DEFAULT_SETTINGS["photo"])
        link_text = settings.get("link_text", DEFAULT_SETTINGS["link_text"])
        link_url = settings.get("link_url", DEFAULT_SETTINGS["link_url"])

        keyboard = [[InlineKeyboardButton(link_text, url=link_url)]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        if CHANNEL_ID:
            try:
                if photo:
                    await bot.send_photo(chat_id=CHANNEL_ID, photo=photo, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
                else:
                    await bot.send_message(chat_id=CHANNEL_ID, text=caption, reply_markup=reply_markup, parse_mode="HTML")
            except Exception as e:
                log.error(f"Failed to send to channel. Error: {e}")

        try:
            await bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)
        except Exception as e:
            log.error(f"Failed to lock group. Error: {e}")

        try:
            if photo:
                await bot.send_photo(chat_id=GROUP_ID, photo=photo, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
            else:
                await bot.send_message(chat_id=GROUP_ID, text=caption, reply_markup=reply_markup, parse_mode="HTML")
        except Exception as e:
            log.error(f"Failed to send to group. Error: {e}")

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

# ---------- Welcome New Members in GROUP ----------
async def handle_new_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # فقط گروه تست را چک می‌کند
    if update.chat_member.chat.id != GROUP_ID:
        return

    old_status = update.chat_member.old_chat_member.status
    new_status = update.chat_member.new_chat_member.status
    
    if old_status in ["left", "kicked"] and new_status == "member":
        user = update.chat_member.new_chat_member.user
        mention = user.mention_html()
        welcome_text = settings.get("welcome_text", DEFAULT_SETTINGS["welcome_text"])
        
        try:
            await context.bot.send_message(
                chat_id=GROUP_ID,
                text=f"👋 خوش آمدی {mention}!\n\n{welcome_text}",
                parse_mode="HTML"
            )
        except Exception as e:
            log.error(f"Could not send welcome to group: {e}")

# ---------- Admin Menu ----------
def get_admin_menu():
    keyboard = [
        [InlineKeyboardButton("🔄 تغییر متن یا عکس استریم", callback_data="menu_change_live")],
        [InlineKeyboardButton("👋 تغییر متن خوش‌آمدگویی", callback_data="menu_change_welcome")], # دکمه جدید
        [InlineKeyboardButton("🔗 راهنمای تغییر لینک دکمه", callback_data="menu_set_link_help")],
        [InlineKeyboardButton("📊 وضعیت ورکر", callback_data="menu_status"), InlineKeyboardButton("🧪 تست استریم", callback_data="menu_test")],
        [InlineKeyboardButton("🔒 بستن دستی گروه", callback_data="menu_close"), InlineKeyboardButton("🔓 باز کردن دستی گروه", callback_data="menu_open")]
    ]
    return InlineKeyboardMarkup(keyboard)

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    await update.effective_message.reply_text(
        "👋 سلام ادمین عزیز!\n"
        "برای مدیریت ربات، از <b>دکمه‌های زیر</b> استفاده کنید:",
        reply_markup=get_admin_menu(),
        parse_mode="HTML"
    )

async def handle_menu_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    
    if not is_admin(query.from_user.id):
        await query.message.reply_text("❌ شما ادمین نیستید.")
        return

    data = query.data

    if data == "menu_change_live":
        AWAITING_CHANGE.add(query.from_user.id)
        context.user_data['waiting_for'] = 'live'
        await query.message.reply_text(
            "🔄 <b>تغییر پیام استریم</b>\n\n"
            "لطفاً روی <b>همین پیام</b> (با دکمه Reply) ریپلای بزنید و:\n"
            "📝 یک <b>متن</b> بفرستید (برای لینک‌دار کردن از تگ <code>&lt;a href='...'&gt;</code> استفاده کنید).\n"
            "🖼 یک <b>عکس</b> بفرستید تا عکس تغییر کند.\n\n"
            "برای انصراف، دستور /cancel را بزنید.",
            parse_mode="HTML"
        )
    elif data == "menu_change_welcome": # هندل کردن دکمه جدید
        AWAITING_CHANGE.add(query.from_user.id)
        context.user_data['waiting_for'] = 'welcome'
        await query.message.reply_text(
            "👋 <b>تغییر متن خوش‌آمدگویی</b>\n\n"
            "لطفاً روی <b>همین پیام</b> (با دکمه Reply) ریپلای بزنید و <b>متن جدید</b> را بفرستید.\n\n"
            "برای انصراف، دستور /cancel را بزنید.",
            parse_mode="HTML"
        )
    elif data == "menu_set_link_help":
        await query.message.reply_text(
            "🔗 <b>تنظیم لینک دکمه</b>\n\n"
            "برای تغییر لینک دکمه شیشه‌ای زیر پیام استریم، کافیه این متن رو کپی کنی، لینک خودت رو جاش بذاری و بفرستی:\n\n"
            "<code>/set_link https://www.aparat.com/hysnixi/live ✨ مشاهده‌ی لایو ✨</code>",
            parse_mode="HTML"
        )
    elif data == "menu_status":
        live = await fetch_status()
        await query.message.reply_text(
            f"📊 وضعیت زنده از ورکر: <b>{live}</b>\n"
            f"📌 آخرین وضعیت ذخیره‌شده: <b>{state.get('last_status')}</b>",
            parse_mode="HTML"
        )
    elif data == "menu_test":
        await apply_state(context.application, True)
        await query.message.reply_text("🧪 تست انجام شد: پیام به کانال و گروه ارسال شد و گروه بسته شد.")
    elif data == "menu_close":
        try:
            await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=LOCKED_PERMS)
            await query.message.reply_text("🔒 گروه بسته شد.")
        except Exception as e:
            await query.message.reply_text(f"❌ خطا در بستن گروه: {e}")
    elif data == "menu_open":
        try:
            await context.bot.set_chat_permissions(chat_id=GROUP_ID, permissions=OPEN_PERMS)
            await query.message.reply_text("🔓 گروه باز شد.")
        except Exception as e:
            await query.message.reply_text(f"❌ خطا در باز کردن گروه: {e}")

# ---------- Other Handlers ----------
async def handle_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not is_admin(user_id) or user_id not in AWAITING_CHANGE:
        return
    
    if not update.message.reply_to_message or update.message.reply_to_message.from_user.id != context.bot.id:
        return

    waiting_for = context.user_data.get('waiting_for', 'live')

    if waiting_for == 'welcome':
        if update.message.text:
            settings["welcome_text"] = update.message.text
            save_json(SETTINGS_FILE, settings)
            AWAITING_CHANGE.remove(user_id)
            context.user_data.pop('waiting_for', None)
            await update.message.reply_text(f"✅ متن خوش‌آمدگویی جدید ذخیره شد:\n\n{update.message.text}")
        else:
            await update.message.reply_text("❌ لطفاً فقط یک متن بفرستید.")
        return

    # منطق تغییر متن/عکس استریم
    AWAITING_CHANGE.remove(user_id)
    context.user_data.pop('waiting_for', None)

    if update.message.photo:
        settings["photo"] = update.message.photo[-1].file_id
        save_json(SETTINGS_FILE, settings)
        await update.message.reply_text("✅ عکس جدید با موفقیت ذخیره شد.")
    elif update.message.text:
        settings["caption"] = update.message.text
        save_json(SETTINGS_FILE, settings)
        try:
            await update.message.reply_text(f"✅ متن جدید ذخیره شد.\n\nپیش‌نمایش:\n{update.message.text}", parse_mode="HTML")
        except Exception:
            await update.message.reply_text(f"✅ متن جدید ذخیره شد.\n\nپیش‌نمایش:\n{update.message.text}")
    else:
        await update.message.reply_text("❌ فقط متن یا عکس قابل قبول است.")

async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id): return
    if update.effective_user.id in AWAITING_CHANGE:
        AWAITING_CHANGE.remove(update.effective_user.id)
        context.user_data.pop('waiting_for', None)
        await update.effective_message.reply_text("❌ عملیات تغییر لغو شد.")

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

async def handle_keywords(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text: return
    text = update.message.text.lower()
    for config in KEYWORD_CONFIG:
        if any(keyword in text for keyword in config["keywords"]):
            if "reply_text" in config:
                await update.message.reply_text(config["reply_text"], reply_to_message_id=update.message.message_id)
            elif "url" in config:
                keyboard = [[InlineKeyboardButton(config["button_text"], url=config["url"])]]
                await update.message.reply_text("لینک مورد نظر شما:", reply_markup=InlineKeyboardMarkup(keyboard), reply_to_message_id=update.message.message_id)
            break

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ---------- Main ----------
def main() -> None:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("set_link", cmd_set_link))
    
    app.add_handler(CallbackQueryHandler(handle_menu_callbacks))
    
    app.add_handler(MessageHandler(
        filters.REPLY & (filters.TEXT | filters.PHOTO) & filters.ChatType.PRIVATE, 
        handle_admin_reply
    ))
    
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS, handle_keywords))
    
    # هندلر خوش‌آمدگویی به اعضای جدید گروه
    app.add_handler(ChatMemberHandler(handle_new_member, ChatMemberHandler.CHAT_MEMBER))

    app.job_queue.run_repeating(poll_job, interval=POLL_INTERVAL, first=5)

    log.info("Bot started. Polling %s every %ss", WORKER_URL, POLL_INTERVAL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
