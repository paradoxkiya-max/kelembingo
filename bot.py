import logging
import os
import re
import math
import hashlib
import asyncio
import uuid
from urllib.parse import quote
from datetime import datetime, timezone

from telegram import (
    Update, KeyboardButton, CopyTextButton,
    ReplyKeyboardMarkup, ReplyKeyboardRemove,
    InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo,
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters,
)
from config import (
    db, BOT_TOKEN, ADMIN_CHAT_ID, ADMIN_BOT_TOKEN,
    DEFAULT_STAKE_10, DEFAULT_STAKE_20,
    SUPPORT_USERNAME, REFERRAL_BONUS, BONUS_TO_ETB_RATE, MIN_WITHDRAW, MAX_WITHDRAW,
    TELEBIRR_NUMBER,
)
from telegram import Bot
from telegram_menu import configure_game_bot_menu
from handlers.user_manager import UserManager
from handlers.bot_content import get_bot_text, invalidate_cache, get_config_value, preload_bot_content
from firestore_db import FieldFilter, Increment

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _payment_text(source, key, database=None, **kwargs):
    """Return payment-flow copy in the user's saved language."""
    user = getattr(source, "effective_user", None) or getattr(source, "from_user", None)
    language = _user_language(source, user)
    return get_bot_text(key, database if database is not None else db, language=language, **kwargs)


LANGUAGES = {
    "en": "🇬🇧 English", "am": "🇪🇹 አማርኛ", "om": "🇪🇹 Afaan Oromoo",
    "so": "🇪🇹 Soomaali", "ti": "🇪🇹 ትግርኛ",
}
HISTORY_LABELS = {
    "en": {"won": "Won", "lost": "Lost", "stake": "Stake", "derash": "Derash", "wins": "wins"},
    "am": {"won": "አሸነፈ", "lost": "ተሸነፈ", "stake": "ውርርድ", "derash": "ድራሽ", "wins": "ድሎች"},
    "om": {"won": "Mo'ate", "lost": "Mo'ame", "stake": "Qooddii", "derash": "Derash", "wins": "mo'annoowwan"},
    "so": {"won": "Wuu guuleystay", "lost": "Wuu guuldarray", "stake": "Lacagta", "derash": "Derash", "wins": "guulo"},
    "ti": {"won": "ሰዓረ", "lost": "ተሳዕረ", "stake": "ውርርድ", "derash": "ድራሽ", "wins": "ዓወታት"},
}
ACTION_LABELS = {
    "en": {"contact": "📱 Share Contact", "join": "✅ Join @akibingo", "verify": "🔄 Verify Subscription", "why": "❓ Why?", "back": "⬅️ Back", "confirm": "✅ Confirm", "cancel": "❌ Cancel", "wait": "⏳ Please wait…", "convert": "✅ Convert {coins} coins → {etb} ETB"},
    "am": {"contact": "📱 እውቂያ አጋራ", "join": "✅ @akibingo ይቀላቀሉ", "verify": "🔄 አባልነት ያረጋግጡ", "why": "❓ ለምን?", "back": "⬅️ ተመለስ", "confirm": "✅ አረጋግጥ", "cancel": "❌ ሰርዝ", "wait": "⏳ እባክዎ ይጠብቁ…", "convert": "✅ {coins} ሳንቲም ወደ {etb} ETB ቀይር"},
    "om": {"contact": "📱 Quunnamtii qoodi", "join": "✅ @akibingoo irratti makami", "verify": "🔄 Miseensummaa mirkaneessi", "why": "❓ Maaliif?", "back": "⬅️ Duub-deebi'i", "confirm": "✅ Mirkaneessi", "cancel": "❌ Haqi", "wait": "⏳ Maaloo eegi…", "convert": "✅ Saantima {coins} gara {etb} ETB jijjiiri"},
    "so": {"contact": "📱 La wadaag xiriirka", "join": "✅ Ku biir @akibingoo", "verify": "🔄 Xaqiiji xubinnimada", "why": "❓ Sabab?", "back": "⬅️ Dib u noqo", "confirm": "✅ Xaqiiji", "cancel": "❌ Jooji", "wait": "⏳ Fadlan sug…", "convert": "✅ Beddel {coins} qadaadiic → {etb} ETB"},
    "ti": {"contact": "📱 ርክብ ኣካፍል", "join": "✅ ናብ @akibingoo ተጸንበር", "verify": "🔄 ኣባልነት ኣረጋግጽ", "why": "❓ ስለምንታይ?", "back": "⬅️ ተመለስ", "confirm": "✅ ኣረጋግጽ", "cancel": "❌ ሰርዝ", "wait": "⏳ በጃኻ ተጸበ…", "convert": "✅ {coins} ሳንቲም ናብ {etb} ETB ቀይር"},
}


def _action_label(key, language="en", **values):
    template = ACTION_LABELS.get(language, ACTION_LABELS["en"]).get(key, ACTION_LABELS["en"][key])
    return template.format(**values)


_LANGUAGE_CACHE = {}

MENU_LABELS = {
    "en": ["Play 🎮", "Register 📝", "Check Balance 💵", "Deposit 💵", "Contact Support ☎️", "Instruction 📖", "Transfer 🎁", "Withdraw 🤑", "Invite 🔗", "Convert Bonus 💸", "🚀 Play Now", "🌐 Language"],
    "am": ["ተጫወት 🎮", "ተመዝገብ 📝", "ቀሪ ሂሳብ 💵", "ገቢ አድርግ 💵", "ድጋፍ ☎️", "መመሪያ 📖", "አስተላልፍ 🎁", "አውጣ 🤑", "ጋብዝ 🔗", "ቦነስ ቀይር 💸", "🚀 አሁን ተጫወት", "🌐 ቋንቋ"],
    "om": ["Taphadhu 🎮", "Galmaa'i 📝", "Baay'ina maallaqaa 💵", "Maallaqa galchi 💵", "Deeggarsa ☎️", "Qajeelfama 📖", "Maallaqa dabarsi 🎁", "Maallaqa baasi 🤑", "Hiriyoota affeeri 🔗", "Bonas jijjiiri 💸", "🚀 Amma taphadhu", "🌐 Afaan"],
    "so": ["Ciyaar 🎮", "Isdiiwaangeli 📝", "Haraaga 💵", "Lacag dhig 💵", "Taageero ☎️", "Tilmaamo 📖", "Lacag dir 🎁", "Lacag la bax 🤑", "Saaxiib casuun 🔗", "Bonus beddel 💸", "🚀 Hadda ciyaar", "🌐 Luuqad"],
    "ti": ["ተጻወት 🎮", "ተመዝገብ 📝", "ሚዛን ርአ 💵", "ገንዘብ ኣእቱ 💵", "ደገፍ ☎️", "መምርሒ 📖", "ኣመሓላልፍ 🎁", "ኣውጽእ 🤑", "ዓርኪ ዓድም 🔗", "ቦነስ ቀይር 💸", "🚀 ሕጂ ተጻወት", "🌐 ቋንቋ"],
}

def _user_language(source, user=None):
    user = user or getattr(source, "effective_user", None) or getattr(source, "from_user", None)
    user_id = getattr(user, "id", None)
    if user_id in _LANGUAGE_CACHE:
        return _LANGUAGE_CACHE[user_id]
    code = str(getattr(user, "language_code", "") or "").lower().split("-")[0]
    return code if code in LANGUAGES else "en"


async def _language_for_id(user_id):
    """Get a recipient's saved locale for background notifications."""
    cached = _LANGUAGE_CACHE.get(user_id)
    if cached in LANGUAGES:
        return cached
    try:
        profile = await user_manager.get_user(user_id)
        language = (profile or {}).get("language")
        if language in LANGUAGES:
            _LANGUAGE_CACHE[user_id] = language
            return language
    except Exception:
        logger.debug("Could not load saved language for user %s", user_id)
    return "en"

def _main_keyboard(language="en"):
    labels = MENU_LABELS.get(language, MENU_LABELS["en"])
    callbacks = ["menu_play", "menu_register", "menu_balance", "menu_deposit", "menu_support", "menu_instruction", "menu_transfer", "menu_withdraw", "menu_invite", "menu_bonus"]
    buttons = [InlineKeyboardButton(labels[i], callback_data=callbacks[i]) for i in range(10)]
    rows = [[buttons[i], buttons[i + 1]] for i in range(0, 10, 2)]
    rows.extend([
        [InlineKeyboardButton(labels[10], web_app=WebAppInfo(url=WEBAPP_URL))],
        [InlineKeyboardButton(labels[11], callback_data="menu_language")],
    ])
    return InlineKeyboardMarkup(rows)

def _language_keyboard(language="en"):
    language_buttons = [
        KeyboardButton(label) for label in LANGUAGES.values()
    ]
    rows = [language_buttons[i:i + 2] for i in range(0, len(language_buttons), 2)]
    rows.append([KeyboardButton(_action_label("back", language))])
    return ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True)


_LANGUAGE_BUTTONS = {label: code for code, label in LANGUAGES.items()}
_LANGUAGE_BUTTON_PATTERN = "^(" + "|".join(re.escape(label) for label in _LANGUAGE_BUTTONS) + ")$"
_LANGUAGE_BACK_PATTERN = "^(" + "|".join(
    re.escape(_action_label("back", code)) for code in LANGUAGES
) + ")$"

# Top-level player requests (commands, menu buttons, language picker responses,
# Cancel) start a fresh interaction. A guard in group -1 ends any conversation
# that was still waiting for input so its state cannot swallow the new request
# or treat it as an answer to the previous flow.
_FRESH_CALLBACK_PATTERN = r"^(?:menu_|bal_|language_|subscription_)"
_FRESH_TEXT_FILTER = (
    filters.COMMAND
    | filters.Regex(_LANGUAGE_BUTTON_PATTERN)
    | filters.Regex(_LANGUAGE_BACK_PATTERN)
    | filters.Regex("^Cancel$")
    | filters.Regex(
        r"(?i).*(?:balance|invite|instruction|help|support|contact|play|deposit|withdraw|transfer|bonus|register).*"
    )
)
_FLOW_USER_DATA_KEYS = (
    "deposit_method",
    "deposit_amount",
    "telebirr_name",
    "withdraw_amount",
    "withdraw_method",
    "withdraw_cbe_account_number",
    "withdraw_idempotency_key",
    "transfer_to",
    "transfer_to_name",
    "transfer_amount",
    "transfer_operation_key",
    "convert_etb",
    "convert_coins",
    "convert_operation_key",
)


async def _begin_fresh_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Drop any interrupted flow so every new request is handled fresh."""
    application = getattr(context, "application", None)
    for handlers in getattr(application, "handlers", {}).values():
        for conversation in handlers:
            if not isinstance(conversation, ConversationHandler):
                continue
            try:
                key = conversation._get_key(update)
                conversation._conversations.pop(key, None)
            except Exception:
                logger.debug("Could not clear conversation state", exc_info=True)
    for key in _FLOW_USER_DATA_KEYS:
        context.user_data.pop(key, None)


async def _send_processing_message(message):
    """Acknowledge slower operations immediately without changing the final response."""
    try:
        language = _user_language(message)
        text = {"am": "⏳ እባክዎ ይጠብቁ…", "om": "⏳ Maaloo eegi…", "so": "⏳ Fadlan sug…", "ti": "⏳ በጃኻ ተጸበ…"}
        return await message.reply_text(text.get(language, "⏳ Please wait…"))
    except Exception:
        return None


async def _remove_processing_message(message):
    if message is None:
        return
    try:
        await message.delete()
    except Exception:
        pass


user_manager = UserManager(db)
_withdraw_locks = {}
ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')

# ─── Conversation states ───
REG_NAME, REG_CONTACT = 0, 1
AWAIT_PHOTO = 3
DEPOSIT_AMOUNT, DEPOSIT_TELEBIRR_NAME = 11, 12
DEPOSIT_CONFIRM, DEPOSIT_TXN_NUMBER = 14, 15
DEPOSIT_METHOD = 16
WITHDRAW_AMOUNT, WITHDRAW_TELEBIRR_NAME = 4, 13
WITHDRAW_METHOD, WITHDRAW_CBE_NAME, WITHDRAW_CBE_ACCOUNT = 17, 18, 19
TRANSFER_ID, TRANSFER_AMOUNT, TRANSFER_CONFIRM = 6, 7, 8
BONUS_CONFIRM = 9
PLAY_STAKE = 10

MAIN_KEYBOARD = ReplyKeyboardRemove()
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://kelembingo-frontend-i8yy-9m27.onrender.com/")
REQUIRED_CHANNEL = "@akibingo"
REQUIRED_CHANNEL_URL = "https://t.me/akibingo"
MAIN_INLINE_KEYBOARD = _main_keyboard()


SUBSCRIPTION_PROMPT = (
    "🔒 Join Required\n\n"
    "🎯 To use the bot, you must join our official channel:\n\n"
    "📢 @akibingo\n\n"
    "Why join?\n"
    "• 🎲 Unlock all bingo rooms\n"
    "• 💎 Faster payout approvals\n"
    "• 🔔 Stay updated with new features\n\n"
    "Join now and try again!"
)

SUBSCRIPTION_WHY = (
    "📋 Why Subscription is Required\n\n"
    "1. Security & Verification:\n"
    "   • 🛡️ Ensures you're a real player\n"
    "   • 🚫 Reduces fraud and abuse\n"
    "   • 🔒 Protects everyone's balance\n\n"
    "2. Better Service:\n"
    "   • ⚡ Priority support\n"
    "   • 💎 Faster withdrawals\n"
    "   • 🎁 Exclusive bonuses\n\n"
    "3. Communication:\n"
    "   • 🔔 Important updates\n"
    "   • 🏆 Tournament announcements\n"
    "   • 🎉 Special events\n\n"
    "4. Community:\n"
    "   • 🤝 Connect with other players\n"
    "   • 💬 Share tips and strategies\n"
    "   • 🎮 Grow together\n\n"
    "Joining is free and takes just 10 seconds!"
)

SUBSCRIPTION_LOCALIZED = {
    "am": (
        "🔒 የሚያስፈልግ ቻናል ይቀላቀሉ\n\n🎯 ቦቱን ለመጠቀም ይህን ይፋዊ ቻናል ይቀላቀሉ፦\n📢 @akibingo\n\n"
        "ይቀላቀሉ እና እንደገና ይሞክሩ።",
        "📋 ለምን ቻናሉን መቀላቀል ያስፈልጋል?\n\n"
        "🛡️ የተጫዋች ደህንነትን ይጠብቃል።\n⚡ ፈጣን ድጋፍና ክፍያ ያግዛል።\n"
        "🔔 አስፈላጊ ዝመናዎችንና ውድድሮችን ያሳውቃል።\n\nመቀላቀል ነፃ ነው።"
    ),
    "om": (
        "🔒 Chaanaalii barbaachisaa ta'e irratti makami\n\n🎯 Boticha fayyadamuuf chaanaalii keenya @akibingo irratti makami.\n"
        "Amma makamiitii irra deebi'ii yaali.",
        "📋 Maaliif chaanaalii kana irratti makamuu qabda?\n\n🛡️ Nageenya taphataa mirkaneessa.\n"
        "⚡ Deeggarsa fi kaffaltii saffisaa argatta.\n🔔 Oduu haaraa fi dorgommii ni beeksisa.\n\nMakamuu bilisa."
    ),
    "so": (
        "🔒 Ku biir kanaalka loo baahan yahay\n\n🎯 Si aad bot-ka u isticmaasho, ku biir kanaalkayaga rasmiga ah: @akibingo.\n"
        "Hadda ku biir oo mar kale isku day.",
        "📋 Maxaa kanaalka loogu biirayaa?\n\n🛡️ Wuxuu xaqiijiyaa amniga ciyaartoyda.\n"
        "⚡ Waxaad helaysaa taageero iyo lacag-bixin degdeg ah.\n🔔 Wuxuu kuu sheegaa wararka iyo tartamada.\n\nKu biiristu waa bilaash."
    ),
    "ti": (
        "🔒 ኣድላዪ ቻነል ተጸንበር\n\n🎯 ነቲ bot ንምጥቃም ናብ ወግዓዊ ቻነልና @akibingo ተጸንበር።\n"
        "ሕጂ ተጸንቢርካ እንደገና ፈትን።",
        "📋 ስለምንታይ ናብዚ ቻነል ትጽንበር?\n\n🛡️ ድሕነት ተጻወትቲ የረጋግጽ።\n"
        "⚡ ቅልጡፍ ደገፍን ክፍሊትን ትረክብ።\n🔔 ሓደስቲ ዜናታትን ውድድራትን ይሕብር።\n\nምጽንባር ብነጻ እዩ።"
    ),
}


def _subscription_keyboard(show_why: bool = True, language: str = "en"):
    rows = [
        [InlineKeyboardButton(_action_label("join", language), url=REQUIRED_CHANNEL_URL)],
        [InlineKeyboardButton(_action_label("verify", language), callback_data="subscription_verify")],
    ]
    if show_why:
        rows.append([InlineKeyboardButton(_action_label("why", language), callback_data="subscription_why")])
    else:
        rows.append([InlineKeyboardButton(_action_label("back", language), callback_data="subscription_back")])
    return InlineKeyboardMarkup(rows)


async def _required_channel_status(bot, user_id: int):
    """Return True/False for membership, or None when Telegram could not verify."""
    try:
        member = await bot.get_chat_member(chat_id=REQUIRED_CHANNEL, user_id=user_id)
    except Exception as exc:
        logger.warning("Could not verify @akibingo membership for user %s: %s", user_id, exc)
        return None
    return member.status in {"creator", "administrator", "member"} or (
        member.status == "restricted" and bool(getattr(member, "is_member", False))
    )


async def _send_subscription_prompt(message, warning: str = ""):
    user = getattr(message, "from_user", None)
    language = _user_language(message, user)
    if user:
        try:
            profile = await user_manager.get_user(user.id)
            saved_language = (profile or {}).get("language")
            if saved_language in LANGUAGES:
                language = saved_language
                _LANGUAGE_CACHE[user.id] = language
        except Exception:
            logger.debug("Could not load saved language for subscription prompt")
    text = SUBSCRIPTION_LOCALIZED.get(language, (SUBSCRIPTION_PROMPT, SUBSCRIPTION_WHY))[0]
    if warning:
        warning = {
            "am": "⚠️ አባልነትዎን አሁን ማረጋገጥ አልተቻለም። ቆይተው ይሞክሩ።",
            "om": "⚠️ Miseensummaa kee mirkaneessuun hin danda'amne. Boodarra yaali.",
            "so": "⚠️ Xubinnimada lama xaqiijin karin. Mar dambe isku day.",
            "ti": "⚠️ ኣባልነትካ ምርግጋጽ ኣይተኻእለን። ድሕሪ ግዜ ፈትን።",
        }.get(language, warning)
        text = f"{text}\n\n⚠️ {warning}"
    await message.reply_text(text, reply_markup=_subscription_keyboard(language=language))


def _admin_id():
    return int(ADMIN_CHAT_ID) if ADMIN_CHAT_ID else 0


# ═══════════════════════════════════════════════════════════════════
# /start
# ═══════════════════════════════════════════════════════════════════
async def _send_start_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE, start_args=None):
    user = update.effective_user
    existed = await user_manager.user_exists(user.id)
    u = await user_manager.get_or_create_user(user.id, user.first_name, user.username or "")
    language = u.get("language")
    if language not in LANGUAGES:
        telegram_language = str(getattr(user, "language_code", "") or "").lower().split("-")[0]
        language = telegram_language if telegram_language in LANGUAGES else "en"
        await user_manager.set_language(user.id, language)
    context.user_data["language"] = language
    _LANGUAGE_CACHE[user.id] = language
    keyboard = _main_keyboard(language)

    # Referral tracking — only attribute a referrer to brand-new users, once.
    # The referrer is rewarded later, when this user completes registration.
    if not existed and start_args and start_args[0].startswith("ref_"):
        try:
            referrer_id = int(start_args[0][4:])
            if referrer_id != user.id and await user_manager.get_user(referrer_id):
                await user_manager.set_referred_by(user.id, referrer_id)
        except (ValueError, IndexError):
            pass

    is_reg = u.get('registered') or (u.get('phone') and len(u.get('phone')) > 0)

    if is_reg:
        # Already registered — show full menu
        pw = u.get('play_wallet', 0)
        text = get_bot_text('welcome_registered', db, language=language, name=user.first_name, balance=pw, play_wallet=pw)
        await update.effective_message.reply_text(text, reply_markup=keyboard, parse_mode='Markdown')
    else:
        # New user — needs registration, show banner
        text = get_bot_text('welcome_new', db, language=language)
        kb = keyboard
        banner_path = os.path.join(ASSETS_DIR, 'aki-bingo.jpg')
        try:
            if os.path.exists(banner_path):
                with open(banner_path, 'rb') as photo:
                    await update.effective_message.reply_photo(
                        photo=photo,
                        caption=text,
                        reply_markup=kb,
                        read_timeout=30,
                        write_timeout=60,
                        connect_timeout=30
                    )
            else:
                await update.effective_message.reply_text(text, reply_markup=kb)
        except Exception as e:
            logger.warning(f"Banner upload failed, sending text only: {e}")
            await update.effective_message.reply_text(text, reply_markup=kb)



async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    start_args = list(context.args or [])
    status = await _required_channel_status(context.bot, update.effective_user.id)
    if status is not True:
        context.user_data["subscription_start_args"] = start_args
        warning = (
            "We couldn't verify your membership right now. Please try again shortly."
            if status is None
            else ""
        )
        await _send_subscription_prompt(update.effective_message, warning)
        return

    context.user_data.pop("subscription_start_args", None)
    await _send_start_welcome(update, context, start_args)


async def subscription_why(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        SUBSCRIPTION_LOCALIZED.get(_user_language(update), (SUBSCRIPTION_PROMPT, SUBSCRIPTION_WHY))[1],
        reply_markup=_subscription_keyboard(show_why=False, language=_user_language(update)),
    )


async def subscription_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        SUBSCRIPTION_LOCALIZED.get(_user_language(update), (SUBSCRIPTION_PROMPT, SUBSCRIPTION_WHY))[0],
        reply_markup=_subscription_keyboard(language=_user_language(update)),
    )


async def subscription_verify(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    language = _user_language(update)
    verify_error = {"am": "ኣሁን ማረጋገጥ አልተቻለም። ቆይተው ይሞክሩ።", "om": "Amma mirkaneessuun hin danda'amne. Boodarra yaali.", "so": "Hadda lama xaqiijin karin. Mar dambe isku day.", "ti": "ሕጂ ምርግጋጽ ኣይከኣልን። ድሕሪ ግዜ ፈትን።"}
    join_first = {"am": "መጀመሪያ @akibingo ይቀላቀሉና ከዚያ Verify ይጫኑ።", "om": "Dura @akibingo irratti makami, achiis mirkaneessi tuqi.", "so": "Marka hore ku biir @akibingo, dabadeed taabo xaqiiji.", "ti": "ቅድሚ ኩሉ @akibingo ተጸንበር፣ ድሕሪኡ ኣረጋግጽ ጠውቕ።"}
    verified_answer = {"am": "ምዝገባ ተረጋግጧል!", "om": "Miseensummaan mirkanaa'eera!", "so": "Xubinnimada waa la xaqiijiyay!", "ti": "ኣባልነት ተረጋጊጹ እዩ!"}
    status = await _required_channel_status(context.bot, query.from_user.id)
    if status is None:
        await query.answer(verify_error.get(language, "Couldn't verify right now. Please try again shortly."), show_alert=True)
        return
    if not status:
        await query.answer(join_first.get(language, "Please join @akibingo first, then tap Verify Subscription."), show_alert=True)
        return

    await query.answer(verified_answer.get(language, "Subscription verified!"))
    try:
        verified = {
            "am": "✅ ምዝገባ ተረጋጊጹ እዩ!",
            "om": "✅ Miseensuun mirkanaa'eera!",
            "so": "✅ Diiwaangelinta waa la xaqiijiyay!",
            "ti": "✅ ምጽንባር ተረጋጊጹ እዩ!",
        }.get(_user_language(update), "✅ Subscription verified!")
        await query.edit_message_text(
            verified,
            reply_markup=InlineKeyboardMarkup([]),
        )
    except Exception:
        logger.debug("Could not update subscription prompt for user %s", query.from_user.id)

    start_args = context.user_data.pop("subscription_start_args", [])
    await _send_start_welcome(update, context, start_args)


# ═══════════════════════════════════════════════════════════════════
# 🎮 Play — Opens the Mini App directly
# ═══════════════════════════════════════════════════════════════════

async def handle_play(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)

    if not u:
        await user_manager.get_or_create_user(uid, update.effective_user.first_name, update.effective_user.username or "")
        u = await user_manager.get_user(uid)

    is_registered = u.get('registered') or (u.get('phone') and len(u.get('phone', '')) > 0)

    if not is_registered:
        language = _user_language(update)
        labels = MENU_LABELS.get(language, MENU_LABELS["en"])
        menu = {"am": "🏠 ዋና ምናሌ", "om": "🏠 Baafata Guddaa", "so": "🏠 Menu-ka Guud", "ti": "🏠 ቀንዲ ምናሌ"}
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(labels[1], callback_data="menu_register")],
            [InlineKeyboardButton(menu.get(language, "🏠 Menu"), callback_data="menu_back")],
        ])
        await update.effective_message.reply_text(
            get_bot_text('register_ask_contact', db, language=_user_language(update)),
            reply_markup=kb,
        )
        return

    pw = u.get('play_wallet', 0)
    labels = MENU_LABELS.get(_user_language(update), MENU_LABELS["en"])
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(labels[10], web_app=WebAppInfo(url=WEBAPP_URL))],
    ])
    await update.effective_message.reply_text(
        get_bot_text('play_wallet_info', db, language=_user_language(update), play_wallet=pw),
        reply_markup=kb, parse_mode='Markdown',
    )


# ═══════════════════════════════════════════════════════════════════
# 📝 Register
# ═══════════════════════════════════════════════════════════════════
async def handle_register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    if await user_manager.is_registered(uid):
        u = await user_manager.get_user(uid)
        await update.effective_message.reply_text(
            get_bot_text('register_already', db, language=_user_language(update), name=u.get('first_name', ''), phone=u.get('phone', '')),
            reply_markup=MAIN_INLINE_KEYBOARD,
        )
        return ConversationHandler.END

    kb = ReplyKeyboardMarkup(
        [[KeyboardButton(_action_label("contact", _user_language(update)), request_contact=True)]],
        one_time_keyboard=True, resize_keyboard=True,
    )
    await update.effective_message.reply_text(
        get_bot_text('register_ask_contact', db, language=_user_language(update)),
        reply_markup=kb,
    )
    return REG_CONTACT


async def reg_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    if not contact:
        await update.message.reply_text(get_bot_text('register_ask_contact', db, language=_user_language(update)))
        return REG_CONTACT

    phone = contact.phone_number
    if not phone.startswith('+'):
        phone = '+' + phone

    name = update.effective_user.first_name or ''
    uid = update.effective_user.id
    try:
        result = await user_manager.register_user(
            uid,
            name,
            phone,
            '',
            idempotency_key=f"telegram-registration:{uid}:{update.update_id}",
        )
    except Exception as exc:
        logger.error("Registration write raised for user_id=%s (%s)", uid, type(exc).__name__)
        result = {"ok": False, "error": "database_error"}

    saved_user = await user_manager.get_user(uid) if result.get("ok") else None
    if (
        not result.get("ok")
        or not saved_user
        or not saved_user.get("registered")
        or not saved_user.get("phone")
    ):
        logger.warning(
            "Registration not confirmed for user_id=%s (error=%s)",
            uid,
            result.get("error", "saved_state_not_verified"),
        )
        retry_keyboard = ReplyKeyboardMarkup(
            [[KeyboardButton(_action_label("contact", _user_language(update)), request_contact=True)]],
            one_time_keyboard=True,
            resize_keyboard=True,
        )
        await update.message.reply_text(
            get_bot_text('register_failed', db, language=_user_language(update)),
            reply_markup=retry_keyboard,
        )
        return REG_CONTACT

    await update.message.reply_text(
        get_bot_text('register_complete', db, language=_user_language(update), name=name, phone=phone),
        reply_markup=MAIN_KEYBOARD,
    )

    # Record the referral (once) now that the invited user has registered.
    # Invitation tracking only — no bonus/ETB is awarded.
    referrer_id = await user_manager.count_referral(update.effective_user.id)
    if referrer_id:
        try:
            await context.bot.send_message(
                chat_id=int(referrer_id),
                text=get_bot_text('referral_joined', db, language=await _language_for_id(referrer_id), name=name),
                parse_mode='Markdown',
            )
        except Exception as e:
            logger.warning(f"Could not notify referrer {referrer_id}: {e}")

    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 💵 Check Balance
# ═══════════════════════════════════════════════════════════════════
async def handle_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    info = await user_manager.get_balance_info(uid)
    if not info:
        await update.effective_message.reply_text(get_bot_text('play_need_start', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return

    language = _user_language(update)
    labels = MENU_LABELS.get(language, MENU_LABELS["en"])
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(labels[3], callback_data="bal_deposit"),
         InlineKeyboardButton(labels[7], callback_data="bal_withdraw")],
    ])
    text = get_bot_text(
        'balance_info', db, language=language,
        name=info.get('first_name', update.effective_user.first_name),
        balance=info.get('balance', 0), play_wallet=info.get('play_wallet', 0),
        bonus=info.get('bonus', 0),
    )

    await update.effective_message.reply_text(
        text,
        reply_markup=kb, parse_mode='Markdown',
    )


# ═══════════════════════════════════════════════════════════════════
# 💵 Deposit
# ═══════════════════════════════════════════════════════════════════
async def handle_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        return await _show_deposit_flow(update.callback_query, context)
    return await _show_deposit_flow_msg(update, context)


async def _show_deposit_flow_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await update.effective_message.reply_text(_payment_text(update, 'play_need_start', db), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    # Check pending deposits limit
    pending = db.collection('deposits').where('userId', '==', str(uid)).where('status', '==', 'pending').get()
    if len(list(pending)) >= 3:
        await update.effective_message.reply_text(
            _payment_text(update, 'deposit_too_many', db),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END

    await update.effective_message.reply_text(
        _payment_text(update, 'deposit_choose_method', db),
        reply_markup=_deposit_method_keyboard(_user_language(update)),
    )
    return DEPOSIT_METHOD


async def _show_deposit_flow(query, context):
    uid = query.from_user.id
    u = await user_manager.get_user(uid)
    if not u:
        try:
            await query.edit_message_text(_payment_text(query, 'play_need_start', db))
        except Exception:
            await context.bot.send_message(chat_id=query.message.chat_id, text=_payment_text(query, 'play_need_start', db))
        return ConversationHandler.END
    pending = db.collection('deposits').where('userId', '==', str(uid)).where('status', '==', 'pending').get()
    if len(list(pending)) >= 3:
        try:
            await query.edit_message_text(_payment_text(query, 'deposit_too_many', db))
        except Exception:
            await context.bot.send_message(chat_id=query.message.chat_id, text=_payment_text(query, 'deposit_too_many', db))
        return ConversationHandler.END

    try:
        await query.edit_message_text(
            _payment_text(query, 'deposit_choose_method', db),
            reply_markup=_deposit_method_keyboard(_user_language(query)),
        )
    except Exception:
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=_payment_text(query, 'deposit_choose_method', db),
            reply_markup=_deposit_method_keyboard(_user_language(query)),
        )
    return DEPOSIT_METHOD


def _deposit_method_keyboard(language="en"):
    labels = {
        "en": ("📱 TeleBirr", "🏦 CBE (Commercial Bank of Ethiopia)"),
        "am": ("📱 ቴሌብር", "🏦 ሲቢኢ (የኢትዮጵያ ንግድ ባንክ)"),
        "om": ("📱 TeleBirr", "🏦 Baankii Daldalaa Itoophiyaa (CBE)"),
        "so": ("📱 TeleBirr", "🏦 Bangiga Ganacsiga Itoobiya (CBE)"),
        "ti": ("📱 TeleBirr", "🏦 ባንኪ ንግዲ ኢትዮጵያ (CBE)"),
    }.get(language, ("📱 TeleBirr", "🏦 CBE (Commercial Bank of Ethiopia)"))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(labels[0], callback_data="deposit_method_telebirr")],
        [InlineKeyboardButton(labels[1], callback_data="deposit_method_cbe")],
    ])


async def choose_deposit_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    method = query.data.removeprefix("deposit_method_")
    if method not in {"telebirr", "cbe"}:
        return DEPOSIT_METHOD
    context.user_data["deposit_method"] = method
    await query.edit_message_text(_payment_text(query, "deposit_ask_name", db))
    return DEPOSIT_TELEBIRR_NAME


async def deposit_telebirr_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['telebirr_name'] = update.message.text.strip()
    await update.effective_message.reply_text(_payment_text(update, 'deposit_ask_amount', db))
    return DEPOSIT_AMOUNT


DEPOSIT_COPY_LABELS = {
    "en": "📋 Copy number",
    "am": "📋 ቁጥሩን ኮፒ አድርግ",
    "om": "📋 Lakkoofsa waraabi",
    "so": "📋 Nuqul ka samee lambarka",
    "ti": "📋 ቁጽሪ ቅዳ",
}


def _deposit_copy_markup(copy_value, language="en"):
    """Keep the tappable one-tap copy button alongside the copyable code block."""
    if not copy_value:
        return None
    label = DEPOSIT_COPY_LABELS.get(language, DEPOSIT_COPY_LABELS["en"])
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(label, copy_text=CopyTextButton(text=str(copy_value)))
    ]])


async def deposit_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = float(update.message.text.strip())
        if not math.isfinite(amount) or amount < 10:
            await update.effective_message.reply_text(_payment_text(update, 'deposit_min_amount', db))
            return DEPOSIT_AMOUNT
    except ValueError:
        await update.effective_message.reply_text(_payment_text(update, 'deposit_invalid_number', db))
        return DEPOSIT_AMOUNT

    context.user_data['deposit_amount'] = amount
    language = _user_language(update)
    method = context.user_data.get("deposit_method", "telebirr")
    if method == "cbe":
        account_name = get_bot_text("deposit_cbe_account_name", db, language=language)
        account_number = get_bot_text("deposit_cbe_account_number", db, language=language)
        branch = get_bot_text("deposit_cbe_branch", db, language=language)
        account_type = get_bot_text("deposit_cbe_account_type", db, language=language)
        if not account_number:
            await update.effective_message.reply_text(
                _payment_text(update, "deposit_cbe_unconfigured", db),
                reply_markup=_deposit_method_keyboard(language),
            )
            return DEPOSIT_METHOD
        payment_text = _payment_text(
            update, "deposit_send_cbe", db, amount=int(amount),
            account_name=account_name, account_number=account_number,
            branch=branch, account_type=account_type,
        )
        copy_value = account_number
    else:
        phone = get_bot_text("deposit_phone", db)
        account_name = get_bot_text("deposit_telebirr_account_name", db) or get_bot_text("deposit_cbe_account_name", db)
        payment_text = _payment_text(update, "deposit_send_to", db, amount=int(amount), phone=phone, account_name=account_name)
        copy_value = phone
    await update.effective_message.reply_text(
        payment_text,
        reply_markup=_deposit_copy_markup(copy_value, language),
        parse_mode="Markdown",
    )
    return DEPOSIT_TXN_NUMBER


async def deposit_txn_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)

    if not u:
        await update.effective_message.reply_text(_payment_text(update, 'play_need_start', db), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    txn_number = update.message.text.strip()
    if not txn_number or len(txn_number) < 3:
        await update.effective_message.reply_text(_payment_text(update, 'deposit_invalid_number', db))
        return DEPOSIT_TXN_NUMBER

    processing_message = await _send_processing_message(update.effective_message)

    # Decline any transaction number that was already submitted (pending,
    # approved, or rejected), regardless of user, case, or spacing. This runs
    # before the admin-online check so a repeat submission is always rejected.
    # The shared creator below repeats the check inside the atomic transaction
    # so two concurrent submissions cannot both succeed.
    from settlement import create_deposit, find_duplicate_deposit
    try:
        duplicate = find_duplicate_deposit(db, txn_number)
    except Exception:
        logger.exception("Could not check duplicate deposit transaction for user_id=%s", uid)
        await _remove_processing_message(processing_message)
        await update.effective_message.reply_text(
            _payment_text(update, 'deposit_submit_failed', db),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END
    if duplicate:
        await _remove_processing_message(processing_message)
        await update.effective_message.reply_text(
            _payment_text(update, 'deposit_duplicate_txn', db),
            reply_markup=MAIN_KEYBOARD,
        )
        logger.info("Rejected duplicate deposit transaction for user_id=%s transaction_id=%s existing_deposit_id=%s", uid, txn_number, getattr(duplicate, "id", ""))
        return ConversationHandler.END

    # Check admin online
    admin_online = await _is_admin_online()
    if not admin_online:
        await _remove_processing_message(processing_message)
        await update.effective_message.reply_text(
            _payment_text(update, 'deposit_admin_offline', db),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END

    amount = context.user_data.get('deposit_amount', 0)
    telebirr_name = context.user_data.get('telebirr_name', '')

    deposit_data = {
        'userId': str(uid),
        'username': update.message.from_user.username or '',
        'firstName': update.message.from_user.first_name or '',
        'telebirrName': telebirr_name,
        'paymentMethod': context.user_data.get('deposit_method', 'telebirr'),
        'amount': amount,
        'transactionId': txn_number,
        'senderName': u.get('first_name', 'Unknown') if u else 'Unknown',
        'status': 'pending',
        'createdAt': datetime.now(tz=timezone.utc),
        'processedAt': None,
        'adminNote': '',
    }
    try:
        created = create_deposit(db, deposit_data)
    except Exception:
        logger.exception(
            "Deposit creation failed for user_id=%s method=%s",
            uid,
            deposit_data.get("paymentMethod", "telebirr"),
        )
        await _remove_processing_message(processing_message)
        await update.effective_message.reply_text(
            _payment_text(update, 'deposit_submit_failed', db),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END
    if not created.get("ok"):
        await _remove_processing_message(processing_message)
        error_key = 'deposit_duplicate_txn' if created.get("error") == "duplicate_txn" else 'deposit_submit_failed'
        logger.warning("Deposit creation rejected for user_id=%s: %s", uid, created.get("error"))
        await update.effective_message.reply_text(_payment_text(update, error_key, db), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END
    deposit_id = created["deposit_id"]

    context.user_data.pop('deposit_amount', None)
    context.user_data.pop('telebirr_name', None)
    context.user_data.pop('deposit_method', None)

    await _remove_processing_message(processing_message)
    await update.effective_message.reply_text(
        _payment_text(update, 'deposit_submitted', db, amount=amount, telebirr_name=telebirr_name, transaction_id=txn_number, deposit_id=deposit_id),
        parse_mode='Markdown', reply_markup=MAIN_KEYBOARD,
    )

    await _notify_admin_deposit(deposit_data, deposit_id, context)
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 🎰 Withdraw
# ═══════════════════════════════════════════════════════════════════
async def handle_withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        return await _show_withdraw_flow(update.callback_query, context)
    return await _show_withdraw_flow_msg(update, context)


async def _show_withdraw_flow_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await update.effective_message.reply_text(_payment_text(update, 'play_need_start', db), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    min_withdraw = get_config_value('cfg_min_withdraw', db, as_type=int)
    val = await user_manager.validate_withdrawal(uid, min_withdraw)
    if not val['ok']:
        error_key = f"withdraw_{val['error']}"
        kwargs = {k: v for k, v in val.items() if k != 'ok' and k != 'error'}
        await update.effective_message.reply_text(
            _payment_text(update, error_key, db, **kwargs),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END

    bal = u.get('play_wallet', 0)
    await update.effective_message.reply_text(
        _payment_text(update, 'withdraw_ask_amount', db, balance=bal, min_withdraw=min_withdraw),
        reply_markup=ReplyKeyboardRemove(), parse_mode='Markdown',
    )
    return WITHDRAW_AMOUNT


async def _show_withdraw_flow(query, context):
    uid = query.from_user.id
    u = await user_manager.get_user(uid)
    if not u:
        try:
            await query.edit_message_text(_payment_text(query, 'play_need_start', db))
        except Exception:
            await context.bot.send_message(chat_id=query.message.chat_id, text=_payment_text(query, 'play_need_start', db))
        return ConversationHandler.END

    min_withdraw = get_config_value('cfg_min_withdraw', db, as_type=int)
    val = await user_manager.validate_withdrawal(uid, min_withdraw)
    if not val['ok']:
        error_key = f"withdraw_{val['error']}"
        kwargs = {k: v for k, v in val.items() if k != 'ok' and k != 'error'}
        text = _payment_text(query, error_key, db, **kwargs)
        try:
            await query.edit_message_text(text)
        except Exception:
            await context.bot.send_message(chat_id=query.message.chat_id, text=text)
        return ConversationHandler.END

    bal = u.get('play_wallet', 0)
    try:
        await query.edit_message_text(_payment_text(query, 'withdraw_ask_amount', db, balance=bal, min_withdraw=min_withdraw))
    except Exception:
        await context.bot.send_message(chat_id=query.message.chat_id, text=_payment_text(query, 'withdraw_ask_amount', db, balance=bal, min_withdraw=min_withdraw))
    return WITHDRAW_AMOUNT


async def withdraw_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = float(update.message.text.strip())
        if not math.isfinite(amount):
            await update.effective_message.reply_text(_payment_text(update, 'withdraw_invalid_number', db))
            return WITHDRAW_AMOUNT
    except ValueError:
        await update.effective_message.reply_text(_payment_text(update, 'withdraw_invalid_number', db))
        return WITHDRAW_AMOUNT

    uid = update.effective_user.id
    val = await user_manager.validate_withdrawal(uid, amount)
    if not val['ok']:
        error_key = f"withdraw_{val['error']}"
        kwargs = {k: v for k, v in val.items() if k != 'ok' and k != 'error'}
        await update.effective_message.reply_text(_payment_text(update, error_key, db, **kwargs))
        return WITHDRAW_AMOUNT

    context.user_data['withdraw_amount'] = amount
    context.user_data.pop('withdraw_method', None)
    await update.effective_message.reply_text(
        _payment_text(update, 'withdraw_choose_method', db),
        reply_markup=_withdraw_method_keyboard(_user_language(update)),
    )
    return WITHDRAW_METHOD


def _withdraw_method_keyboard(language="en"):
    labels = {
        "en": ("📱 TeleBirr", "🏦 CBE (Commercial Bank of Ethiopia)"),
        "am": ("📱 ቴሌብር", "🏦 ሲቢኢ (የኢትዮጵያ ንግድ ባንክ)"),
        "om": ("📱 TeleBirr", "🏦 Baankii Daldalaa Itoophiyaa (CBE)"),
        "so": ("📱 TeleBirr", "🏦 Bangiga Ganacsiga Itoobiya (CBE)"),
        "ti": ("📱 TeleBirr", "🏦 ባንኪ ንግዲ ኢትዮጵያ (CBE)"),
    }.get(language, ("📱 TeleBirr", "🏦 CBE (Commercial Bank of Ethiopia)"))
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(labels[0], callback_data="withdraw_method_telebirr")],
        [InlineKeyboardButton(labels[1], callback_data="withdraw_method_cbe")],
    ])


async def choose_withdraw_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    method = query.data.removeprefix("withdraw_method_")
    if method not in {"telebirr", "cbe"}:
        return WITHDRAW_METHOD
    context.user_data["withdraw_method"] = method
    context.user_data.pop("cbe_account_number", None)
    context.user_data.pop("withdraw_cbe_account_number", None)
    if method == "cbe":
        await query.edit_message_text(_payment_text(query, 'withdraw_cbe_ask_name', db))
        return WITHDRAW_CBE_NAME
    await query.edit_message_text(_payment_text(query, 'withdraw_ask_name', db))
    return WITHDRAW_TELEBIRR_NAME


async def withdraw_telebirr_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not name:
        await update.effective_message.reply_text(_payment_text(update, 'withdraw_ask_name', db))
        return WITHDRAW_TELEBIRR_NAME
    context.user_data['telebirr_name'] = name
    context.user_data['withdraw_method'] = 'telebirr'
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    amount = context.user_data.get('withdraw_amount', 0)
    phone = u.get('phone', '') if u else ''
    return await _process_withdraw(update, context, uid, amount, phone)


async def withdraw_cbe_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not name:
        await update.effective_message.reply_text(_payment_text(update, 'withdraw_cbe_ask_name', db))
        return WITHDRAW_CBE_NAME
    context.user_data['telebirr_name'] = name
    context.user_data['withdraw_method'] = 'cbe'
    await update.effective_message.reply_text(_payment_text(update, 'withdraw_cbe_ask_account', db))
    return WITHDRAW_CBE_ACCOUNT


def _normalize_cbe_account(value):
    return re.sub(r"[\s-]+", "", str(value or ""))


async def withdraw_cbe_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    account = _normalize_cbe_account(update.message.text)
    if not account.isdigit() or not (8 <= len(account) <= 20):
        await update.effective_message.reply_text(_payment_text(update, 'withdraw_cbe_invalid_account', db))
        return WITHDRAW_CBE_ACCOUNT
    context.user_data['withdraw_cbe_account_number'] = account
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    amount = context.user_data.get('withdraw_amount', 0)
    phone = u.get('phone', '') if u else ''
    return await _process_withdraw(update, context, uid, amount, phone)


def _clear_withdraw_flow_data(context):
    for key in (
        'withdraw_amount', 'withdraw_method', 'withdraw_cbe_account_number',
        'cbe_account_number', 'withdraw_idempotency_key',
    ):
        context.user_data.pop(key, None)


async def _process_withdraw(update, context, uid, amount, phone):
    processing_message = await _send_processing_message(update.effective_message)
    lock = _withdraw_locks.get(uid)
    if lock is None:
        lock = asyncio.Lock()
        _withdraw_locks[uid] = lock

    async with lock:
        u = await user_manager.get_user(uid)
        if not u:
            await _remove_processing_message(processing_message)
            await update.effective_message.reply_text(_payment_text(update, 'play_need_start', db), reply_markup=MAIN_KEYBOARD)
            return ConversationHandler.END

        validation = await user_manager.validate_withdrawal(uid, amount)
        if not validation.get('ok'):
            await _remove_processing_message(processing_message)
            error_key = f"withdraw_{validation.get('error')}"
            kwargs = {k: v for k, v in validation.items() if k not in ('ok', 'error')}
            await update.effective_message.reply_text(_payment_text(update, error_key, db, **kwargs))
            return ConversationHandler.END

        payment_method = context.user_data.get('withdraw_method', 'telebirr')
        if payment_method not in {'telebirr', 'cbe'}:
            payment_method = 'telebirr'
        account_holder = context.user_data.get('telebirr_name', '')
        cbe_account_number = context.user_data.get('withdraw_cbe_account_number', '')
        withdrawal_data = {
            'userId': str(uid),
            'username': update.effective_user.username or '',
            'firstName': update.effective_user.first_name or '',
            'telebirrName': account_holder,
            'paymentMethod': payment_method,
            'amount': amount,
            'phone': phone,
            'status': 'pending',
            'createdAt': datetime.now(tz=timezone.utc),
            'processedAt': None,
            'adminNote': '',
        }
        if payment_method == 'cbe':
            withdrawal_data['cbeAccountNumber'] = cbe_account_number
        request_key = context.user_data.setdefault(
            'withdraw_idempotency_key',
            f"telegram:{uid}:{uuid.uuid4().hex}",
        )
        from settlement import create_withdrawal
        created = create_withdrawal(db, withdrawal_data, request_key)
        if not created.get('ok'):
            await _remove_processing_message(processing_message)
            error_key = f"withdraw_{created.get('error')}"
            await update.effective_message.reply_text(_payment_text(update, error_key, db), reply_markup=MAIN_KEYBOARD)
            context.user_data.pop('withdraw_idempotency_key', None)
            _clear_withdraw_flow_data(context)
            return ConversationHandler.END
        withdrawal_id = created['withdrawal_id']
        context.user_data.pop('withdraw_idempotency_key', None)

    await _remove_processing_message(processing_message)
    if payment_method == 'cbe':
        submitted_text = _payment_text(
            update, 'withdraw_cbe_submitted', db, amount=amount,
            telebirr_name=account_holder, cbe_account_number=cbe_account_number,
            withdrawal_id=withdrawal_id,
        )
    else:
        submitted_text = _payment_text(
            update, 'withdraw_submitted', db, amount=amount, phone=phone,
            telebirr_name=account_holder, withdrawal_id=withdrawal_id,
        )
    await update.effective_message.reply_text(
        submitted_text,
        reply_markup=MAIN_KEYBOARD, parse_mode='Markdown',
    )
    _clear_withdraw_flow_data(context)

    await _notify_admin_withdrawal(withdrawal_data, withdrawal_id, context)
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 🎁 Transfer
# ═══════════════════════════════════════════════════════════════════
async def handle_transfer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await update.effective_message.reply_text(get_bot_text('play_need_start', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    bal = u.get('play_wallet', 0)
    if bal < 1:
        await update.effective_message.reply_text(
            get_bot_text('transfer_no_balance', db, language=_user_language(update), balance=bal),
            reply_markup=MAIN_KEYBOARD,
        )
        return ConversationHandler.END

    await update.effective_message.reply_text(
        get_bot_text('transfer_ask_id', db, language=_user_language(update), balance=bal),
        reply_markup=ReplyKeyboardRemove(), parse_mode='Markdown',
    )
    return TRANSFER_ID


async def transfer_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        recipient_id = int(update.message.text.strip())
    except ValueError:
        await update.effective_message.reply_text(get_bot_text('transfer_invalid_id', db, language=_user_language(update)))
        return TRANSFER_ID

    if recipient_id == update.effective_user.id:
        await update.effective_message.reply_text(get_bot_text('transfer_self', db, language=_user_language(update)))
        return TRANSFER_ID

    recipient = await user_manager.get_user(recipient_id)
    if not recipient:
        await update.effective_message.reply_text(get_bot_text('transfer_not_found', db, language=_user_language(update)))
        return TRANSFER_ID

    context.user_data['transfer_to'] = recipient_id
    context.user_data['transfer_to_name'] = recipient.get('first_name', 'Unknown')

    await update.effective_message.reply_text(
        get_bot_text('transfer_ask_amount', db, language=_user_language(update), name=recipient.get('first_name', 'Unknown'))
    )
    return TRANSFER_AMOUNT


async def transfer_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = float(update.message.text.strip())
        if not math.isfinite(amount):
            await update.effective_message.reply_text(get_bot_text('transfer_invalid_amount', db, language=_user_language(update)))
            return TRANSFER_AMOUNT
    except ValueError:
        await update.effective_message.reply_text(get_bot_text('transfer_invalid_amount', db, language=_user_language(update)))
        return TRANSFER_AMOUNT

    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    bal = u.get('play_wallet', 0) if u else 0

    if amount < 1 or amount > bal:
        await update.effective_message.reply_text(get_bot_text('transfer_amount_range', db, language=_user_language(update), balance=bal))
        return TRANSFER_AMOUNT

    context.user_data['transfer_amount'] = amount
    context.user_data['transfer_operation_key'] = f"telegram-transfer:{uid}:{uuid.uuid4().hex}"
    to_name = context.user_data.get('transfer_to_name', 'Unknown')

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(_action_label("confirm", _user_language(update)), callback_data="tf_yes"),
         InlineKeyboardButton(_action_label("cancel", _user_language(update)), callback_data="tf_no")],
    ])
    await update.effective_message.reply_text(
        get_bot_text('transfer_confirm', db, language=_user_language(update), amount=amount, name=to_name),
        reply_markup=kb, parse_mode='Markdown',
    )
    return TRANSFER_CONFIRM


async def transfer_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "tf_no":

        await query.edit_message_text(get_bot_text('transfer_cancelled', db, language=_user_language(update)))
        return ConversationHandler.END

    uid = query.from_user.id
    recipient_id = context.user_data.get('transfer_to')
    amount = context.user_data.get('transfer_amount', 0)

    await query.edit_message_text(_action_label("wait", _user_language(update)))
    success = await user_manager.transfer_funds(
        uid,
        recipient_id,
        amount,
        idempotency_key=context.user_data.get('transfer_operation_key'),
    )
    if success:
        to_name = context.user_data.get('transfer_to_name', 'Unknown')
        await query.edit_message_text(
            get_bot_text('transfer_sent', db, language=_user_language(update), amount=amount, name=to_name),
            parse_mode='Markdown',
        )
    else:
        await query.edit_message_text(get_bot_text('transfer_failed', db, language=_user_language(update)))
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 🔄 Convert Bonus
# ═══════════════════════════════════════════════════════════════════
async def handle_convert_bonus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await update.effective_message.reply_text(get_bot_text('play_need_start', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    coins = u.get('bonus', 0)
    if coins <= 0:
        await update.effective_message.reply_text(get_bot_text('bonus_no_coins', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return ConversationHandler.END

    rate = get_config_value("cfg_bonus_to_etb_rate", db, as_type=int)
    etb = coins / rate
    context.user_data['convert_etb'] = etb
    context.user_data['convert_coins'] = coins
    context.user_data['convert_operation_key'] = f"telegram-bonus:{uid}:{uuid.uuid4().hex}"

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(_action_label("convert", _user_language(update), coins=coins, etb=etb), callback_data="bonus_yes"),
         InlineKeyboardButton(_action_label("cancel", _user_language(update)), callback_data="bonus_no")],
    ])
    await update.effective_message.reply_text(
        get_bot_text('bonus_convert_info', db, language=_user_language(update), coins=coins, rate=rate, etb=etb),
        reply_markup=kb, parse_mode='Markdown',
    )
    return BONUS_CONFIRM


async def bonus_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "bonus_no":

        await query.edit_message_text(get_bot_text('bonus_cancelled', db, language=_user_language(update)))
        return ConversationHandler.END

    uid = query.from_user.id
    rate = get_config_value("cfg_bonus_to_etb_rate", db, as_type=int)
    await query.edit_message_text(_action_label("wait", _user_language(update)))
    etb = await user_manager.convert_bonus(
        uid,
        rate,
        idempotency_key=context.user_data.get('convert_operation_key'),
    )
    if etb is not None:
        await query.edit_message_text(get_bot_text('bonus_converted', db, language=_user_language(update), etb=etb))
    else:
        await query.edit_message_text(get_bot_text('bonus_convert_failed', db, language=_user_language(update)))
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 🔗 Invite
# ═══════════════════════════════════════════════════════════════════
async def handle_invite(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    bot_username = context.bot.username if context.bot else "YourBotUsername"
    link = f"https://t.me/{bot_username}?start=ref_{uid}"
    count = await user_manager.get_referral_count(uid)

    language = _user_language(update)
    share_texts = {"am": "🎮 በአኪ ቢንጎ አብረን እንጫወትና እናሸንፍ! አሁን ይጫወቱ፦", "om": "🎮 Aki Bingo waliin taphannee haa mo'annu! Amma taphadhu:", "so": "🎮 Aan ku ciyaarno Aki Bingo oo aan wada guulaysanno! Hadda ciyaar:", "ti": "🎮 ብAki Bingo ሓቢርና ንጻወትን ንዓወትን! ሕጂ ተጻወት:"}
    share_text = quote(share_texts.get(language, "🎮 Join me on Aki Bingo and let's win together! Play now:"))
    share_labels = {"am": "📨 የግብዣ ማገናኛ አጋራ", "om": "📨 Linkii affeerraa qoodi", "so": "📨 La wadaag xiriirka casuumaadda", "ti": "📨 መላግቦ ዕድመ ኣካፍል"}
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            share_labels.get(language, "📨 Share invite link"),
            url=f"https://t.me/share/url?url={quote(link, safe='')}&text={share_text}",
        )],
    ])
    text = get_bot_text('invite_link', db, language=_user_language(update), link=link, count=count)
    try:
        await update.effective_message.reply_text(
            text, reply_markup=kb, parse_mode='Markdown',
        )
    except Exception as e:
        # Never leave the button unresponsive if Markdown parsing fails.
        logger.warning(f"Invite Markdown send failed, sending plain text: {e}")
        await update.effective_message.reply_text(text, reply_markup=kb)


# ═══════════════════════════════════════════════════════════════════
# 📖 Instruction
# ═══════════════════════════════════════════════════════════════════
async def handle_instruction(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    language = _user_language(update)
    menu = {"am": "🏠 ዋና ምናሌ", "om": "🏠 Baafata Guddaa", "so": "🏠 Menu-ka Guud", "ti": "🏠 ቀንዲ ምናሌ"}
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(menu.get(language, "🏠 Menu"), callback_data="menu_back")],
    ])
    await update.effective_message.reply_text(
        get_bot_text('instruction', db, language=_user_language(update)),
        reply_markup=kb, parse_mode='Markdown',
    )


# ═══════════════════════════════════════════════════════════════════
# 🆘 Contact Support
# ═══════════════════════════════════════════════════════════════════
async def handle_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    language = _user_language(update)
    menu = {"am": "🏠 ዋና ምናሌ", "om": "🏠 Baafata Guddaa", "so": "🏠 Menu-ka Guud", "ti": "🏠 ቀንዲ ምናሌ"}
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(menu.get(language, "🏠 Menu"), callback_data="menu_back")],
    ])
    support_username = get_config_value('cfg_support_username', db, as_type=str)
    await update.effective_message.reply_text(
        get_bot_text('support_info', db, language=language, support_username=support_username),
        reply_markup=kb,
    )


# ═══════════════════════════════════════════════════════════════════
# 🏠 Back to Menu
# ═══════════════════════════════════════════════════════════════════
async def handle_menu_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await user_manager.get_or_create_user(uid, update.effective_user.first_name, update.effective_user.username or "")
        u = await user_manager.get_user(uid)
    pw = u.get('play_wallet', 0)
    text = get_bot_text('welcome_registered', db, language=_user_language(update), name=update.effective_user.first_name, balance=pw, play_wallet=pw)
    await update.effective_message.reply_text(text, reply_markup=_main_keyboard(_user_language(update)), parse_mode='Markdown')


async def handle_language_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    language = _user_language(update)
    choose = {"am": "🌐 ቋንቋዎን ይምረጡ፦", "om": "🌐 Afaan kee filadhu:", "so": "🌐 Dooro luqaddaada:", "ti": "🌐 ቋንቋኻ ምረጽ:"}
    await query.message.reply_text(choose.get(language, "🌐 Select your language:"), reply_markup=_language_keyboard(language))


async def handle_language_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    language = _user_language(update)
    choose = {"am": "🌐 ቋንቋዎን ይምረጡ፦", "om": "🌐 Afaan kee filadhu:", "so": "🌐 Dooro luqaddaada:", "ti": "🌐 ቋንቋኻ ምረጽ:"}
    await update.effective_message.reply_text(
        choose.get(language, "🌐 Select your language:"),
        reply_markup=_language_keyboard(language),
    )


async def _confirm_language_choice(update: Update, context: ContextTypes.DEFAULT_TYPE, language: str):
    uid = update.effective_user.id
    await user_manager.set_language(uid, language)
    context.user_data["language"] = language
    _LANGUAGE_CACHE[uid] = language
    changed = {"am": f"✅ ቋንቋ ወደ {LANGUAGES[language]} ተቀይሯል።", "om": f"✅ Afaan gara {LANGUAGES[language]} jijjiirameera.", "so": f"✅ Luuqadda waxaa loo beddelay {LANGUAGES[language]}.", "ti": f"✅ ቋንቋ ናብ {LANGUAGES[language]} ተቐይሩ።"}
    await update.effective_message.reply_text(
        changed.get(language, f"✅ Language changed to {LANGUAGES[language]}"),
        reply_markup=_main_keyboard(language),
    )


async def handle_language_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    language = query.data.removeprefix("language_")
    if language not in LANGUAGES:
        await query.answer("ቋንቋ ኣይቅኑዕን" if _user_language(update) == "ti" else "Luuqad sax ma aha" if _user_language(update) == "so" else "Afaan sirrii miti" if _user_language(update) == "om" else "ትክክለኛ ቋንቋ አይደለም", show_alert=True)
        return
    await query.answer()
    await _confirm_language_choice(update, context, language)


async def handle_language_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    language = _LANGUAGE_BUTTONS.get((update.effective_message.text or "").strip())
    if not language:
        return
    await _confirm_language_choice(update, context, language)


async def handle_language_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await handle_menu_back(update, context)


# ═══════════════════════════════════════════════════════════════════
# Admin notifications
# ═══════════════════════════════════════════════════════════════════
async def _notify_admin_deposit(deposit_data, deposit_id, context):
    try:
        text = get_bot_text('admin_deposit_notification', db, language="en",
            first_name=deposit_data.get('firstName', 'Unknown'),
            username=deposit_data.get('username', ''),
            telebirr_name=deposit_data.get('telebirrName', 'N/A'),
            payment_method=deposit_data.get('paymentMethod', 'telebirr').upper(),
            amount=deposit_data.get('amount', 0),
            transaction_id=deposit_data.get('transactionId', 'N/A'),
            deposit_id=deposit_id,
            timestamp=datetime.now(tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Approve", callback_data=f"approve_{deposit_id}"),
             InlineKeyboardButton("❌ Reject", callback_data=f"reject_{deposit_id}")],
        ])
        bot = Bot(token=ADMIN_BOT_TOKEN) if ADMIN_BOT_TOKEN else context.bot
        await bot.send_message(
            chat_id=_admin_id(), text=text,
            reply_markup=kb, parse_mode='Markdown',
        )
    except Exception as e:
        logger.error(f"Failed to notify admin (deposit): {e}")


async def _notify_admin_withdrawal(withdrawal_data, withdrawal_id, context):
    try:
        method = str(withdrawal_data.get('paymentMethod') or withdrawal_data.get('payment_method') or 'telebirr').lower()
        template = 'admin_withdrawal_notification_cbe' if method == 'cbe' else 'admin_withdrawal_notification'
        text = get_bot_text(template, db, language="en",
            first_name=withdrawal_data.get('firstName', 'Unknown'),
            username=withdrawal_data.get('username', ''),
            telebirr_name=withdrawal_data.get('telebirrName', withdrawal_data.get('telebirr_name', 'N/A')) or 'N/A',
            payment_method=method.upper(),
            cbe_account_number=withdrawal_data.get('cbeAccountNumber', withdrawal_data.get('cbe_account_number', 'N/A')) or 'N/A',
            amount=withdrawal_data.get('amount', 0),
            phone=withdrawal_data.get('phone', 'N/A'),
            withdrawal_id=withdrawal_id,
            timestamp=datetime.now(tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Approve", callback_data=f"approve_withdraw_{withdrawal_id}"),
             InlineKeyboardButton("❌ Reject", callback_data=f"reject_withdraw_{withdrawal_id}")],
        ])
        bot = Bot(token=ADMIN_BOT_TOKEN) if ADMIN_BOT_TOKEN else context.bot
        await bot.send_message(
            chat_id=_admin_id(), text=text,
            reply_markup=kb, parse_mode='Markdown',
        )
    except Exception as e:
        logger.error(f"Failed to notify admin (withdrawal): {e}")


# ═══════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════
async def _is_admin_online() -> bool:
    def _check():
        try:
            doc = db.collection('system').document('admin_status').get()
            if doc.exists:
                return doc.to_dict().get('online', True)
        except Exception:
            pass
        return True
    return await asyncio.to_thread(_check)


# ═══════════════════════════════════════════════════════════════════
# Admin approve/reject (fallback when ADMIN_BOT_TOKEN not set)
# ═══════════════════════════════════════════════════════════════════
async def admin_approve_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != _admin_id():
        return
    deposit_id = query.data.replace("approve_", "")
    try:
        from settlement import settle_deposit
        settled = settle_deposit(db, deposit_id, "approved")
        if not settled.get("ok"):
            if settled.get("error") == "already_processed":
                await query.edit_message_text(get_bot_text('admin_already_processed', db, language=_user_language(update), status=settled.get('status')))
            elif settled.get("error") == "not_found":
                await query.edit_message_text(get_bot_text('admin_deposit_not_found', db, language=_user_language(update)))
            else:
                await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=settled.get('error', 'settlement failed')))
            return
        user_id = settled.get('user_id')
        amount = settled.get('amount', 0)
        if user_id:
            try:
                await context.bot.send_message(chat_id=int(user_id), text=get_bot_text('deposit_approved', db, language=await _language_for_id(user_id), amount=amount))
            except Exception:
                pass
        await query.edit_message_text(get_bot_text('admin_deposit_approved', db, language=_user_language(update), first_name=settled.get('first_name', '?'), amount=amount))
    except Exception as e:
        logger.error(f"Error approving deposit: {e}")
        await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=str(e)[:100]))


async def admin_reject_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != _admin_id():
        return
    deposit_id = query.data.replace("reject_", "")
    try:
        from settlement import settle_deposit
        settled = settle_deposit(db, deposit_id, "rejected")
        if not settled.get("ok"):
            if settled.get("error") == "already_processed":
                await query.edit_message_text(get_bot_text('admin_already_processed', db, language=_user_language(update), status=settled.get('status')))
            elif settled.get("error") == "not_found":
                await query.edit_message_text(get_bot_text('admin_deposit_not_found', db, language=_user_language(update)))
            else:
                await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=settled.get('error', 'settlement failed')))
            return
        user_id = settled.get('user_id')
        if user_id:
            try:
                await context.bot.send_message(chat_id=int(user_id), text=get_bot_text('deposit_rejected', db, language=await _language_for_id(user_id)))
            except Exception:
                pass
        await query.edit_message_text(get_bot_text('admin_deposit_rejected', db, language=_user_language(update), first_name=settled.get('first_name', '?')))
    except Exception as e:
        logger.error(f"Error rejecting deposit: {e}")
        await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=str(e)[:100]))


async def admin_approve_withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != _admin_id():
        return
    wid = query.data.replace("approve_withdraw_", "")
    try:
        from settlement import settle_withdrawal
        settled = settle_withdrawal(db, wid, "approved")
        if not settled.get("ok"):
            if settled.get("error") == "already_processed":
                await query.edit_message_text(get_bot_text('admin_already_processed', db, language=_user_language(update), status=settled.get('status')))
            elif settled.get("error") == "not_found":
                await query.edit_message_text(get_bot_text('admin_withdrawal_not_found', db, language=_user_language(update)))
            else:
                await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=settled.get('error', 'settlement failed')))
            return
        user_id = settled.get('user_id')
        amount = settled.get('amount', 0)
        if user_id:
            try:
                method = settled.get('payment_method') or 'telebirr'
                template = 'withdraw_approved_cbe' if method == 'cbe' else 'withdraw_approved'
                await context.bot.send_message(chat_id=int(user_id), text=get_bot_text(template, db, language=await _language_for_id(user_id), amount=amount, cbe_account_number=settled.get('cbe_account_number', '')))
            except Exception:
                pass
        await query.edit_message_text(get_bot_text('admin_withdrawal_approved', db, language=_user_language(update), first_name=settled.get('first_name', '?'), amount=amount))
    except Exception as e:
        logger.error(f"Error approving withdrawal: {e}")
        await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=str(e)[:100]))


async def admin_reject_withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != _admin_id():
        return
    wid = query.data.replace("reject_withdraw_", "")
    try:
        from settlement import settle_withdrawal
        settled = settle_withdrawal(db, wid, "rejected")
        if not settled.get("ok"):
            if settled.get("error") == "already_processed":
                await query.edit_message_text(get_bot_text('admin_already_processed', db, language=_user_language(update), status=settled.get('status')))
            elif settled.get("error") == "not_found":
                await query.edit_message_text(get_bot_text('admin_withdrawal_not_found', db, language=_user_language(update)))
            else:
                await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=settled.get('error', 'settlement failed')))
            return
        user_id = settled.get('user_id')
        amount = settled.get('amount', 0)
        if user_id:
            try:
                await context.bot.send_message(chat_id=int(user_id), text=get_bot_text('withdraw_rejected', db, language=await _language_for_id(user_id), amount=amount))
            except Exception:
                pass
        await query.edit_message_text(get_bot_text('admin_withdrawal_rejected', db, language=_user_language(update), first_name=settled.get('first_name', '?'), amount=amount))
    except Exception as e:
        logger.error(f"Error rejecting withdrawal: {e}")
        await query.edit_message_text(get_bot_text('admin_error', db, language=_user_language(update), error=str(e)[:100]))


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(get_bot_text('cancel', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# 🆘 Support (slash command)
# ═══════════════════════════════════════════════════════════════════
async def handle_support_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    support_username = get_config_value('cfg_support_username', db, as_type=str)
    await update.effective_message.reply_text(
        get_bot_text('support_info', db, language=_user_language(update), support_username=support_username)
    )


# ═══════════════════════════════════════════════════════════════════
# 🏆 Leaderboard
# ═══════════════════════════════════════════════════════════════════
async def handle_leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    language = _user_language(update)
    labels = HISTORY_LABELS.get(language, HISTORY_LABELS["en"])
    leaders = await user_manager.get_leaderboard(10)
    if not leaders:
        await update.effective_message.reply_text(get_bot_text('leaderboard_no_games', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return

    lines = [get_bot_text('leaderboard_title', db, language=_user_language(update))]
    medals = ["🥇", "🥈", "🥉"]
    for i, u in enumerate(leaders):
        prefix = medals[i] if i < 3 else f" {i+1}."
        name = u.get('first_name', 'Unknown')
        wins = u.get('wins', 0)
        lines.append(f"{prefix} *{name}* — {wins} {labels['wins']}")

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_KEYBOARD, parse_mode='Markdown')


# ═══════════════════════════════════════════════════════════════════
# 📜 History
# ═══════════════════════════════════════════════════════════════════
async def handle_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    language = _user_language(update)
    labels = HISTORY_LABELS.get(language, HISTORY_LABELS["en"])
    uid = update.effective_user.id
    history = await user_manager.get_user_history(uid, 10)
    if not history:
        await update.effective_message.reply_text(get_bot_text('history_no_games', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return

    lines = [get_bot_text('history_title', db, language=_user_language(update))]
    for g in history:
        result = f"✅ {labels['won']}" if g.get('won') else f"❌ {labels['lost']}"
        stake = g.get('stake', 0)
        prize = g.get('prize', 0)
        date = g.get('created_at', '')
        if hasattr(date, 'strftime'):
            date = date.strftime('%m/%d %H:%M')
        lines.append(f"• {result} — {labels['stake']}: {stake} ETB, {labels['derash']}: {prize} ETB  {date}")

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_KEYBOARD, parse_mode='Markdown')


# ═══════════════════════════════════════════════════════════════════
# 📊 Stats
# ═══════════════════════════════════════════════════════════════════
async def handle_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    u = await user_manager.get_user(uid)
    if not u:
        await update.effective_message.reply_text(get_bot_text('play_need_start', db, language=_user_language(update)), reply_markup=MAIN_KEYBOARD)
        return

    total = u.get('total_games', 0)
    wins = u.get('wins', 0)
    losses = u.get('losses', 0)
    win_rate = f"{(wins / total * 100):.1f}%" if total > 0 else "N/A"

    text = get_bot_text('stats_title', db, language=_user_language(update), total=total, wins=wins, losses=losses,
        win_rate=win_rate, balance=u.get('play_wallet', 0), play_wallet=u.get('play_wallet', 0), bonus=u.get('bonus', 0))
    await update.effective_message.reply_text(text, reply_markup=MAIN_KEYBOARD, parse_mode='Markdown')


# ═══════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════
async def _configure_telegram_menu(application: Application):
    """Expose the bot's supported commands in Telegram's input-area menu."""
    await configure_game_bot_menu(application.bot)


def create_application():
    """Build the game bot Application for polling or webhook delivery."""
    preload_bot_content(db)
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(_configure_telegram_menu)
        .read_timeout(30)
        .write_timeout(30)
        .connect_timeout(30)
        .pool_timeout(30)
        .build()
    )


    # ─── /start ───
    app.add_handler(CommandHandler("start", start))

    # ─── Slash commands for Telegram menu ───
    app.add_handler(CommandHandler("play", handle_play))
    app.add_handler(CommandHandler("balance", handle_balance))
    app.add_handler(CommandHandler("invite", handle_invite))
    app.add_handler(CommandHandler("help", handle_instruction))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(MessageHandler(filters.Regex("^Cancel$"), cancel))
    app.add_handler(CommandHandler("support", handle_support_cmd))
    app.add_handler(CommandHandler("leaderboard", handle_leaderboard))
    app.add_handler(CommandHandler("history", handle_history))
    app.add_handler(CommandHandler("stats", handle_stats))

    # ─── Language reply keyboard handlers ───
    app.add_handler(MessageHandler(filters.Regex(_LANGUAGE_BUTTON_PATTERN), handle_language_text))
    app.add_handler(MessageHandler(filters.Regex(_LANGUAGE_BACK_PATTERN), handle_language_back))

    # ─── Simple menu handlers (no conversation needed) ───
    app.add_handler(MessageHandler(filters.Regex("(?i).*(balance).*"), handle_balance))
    app.add_handler(MessageHandler(filters.Regex("(?i).*(invite).*"), handle_invite))
    app.add_handler(MessageHandler(filters.Regex("(?i).*(instruction|help).*"), handle_instruction))
    app.add_handler(MessageHandler(filters.Regex("(?i).*(support|contact).*"), handle_support))

    # ─── Play handler (no conversation — just opens webapp) ───
    app.add_handler(MessageHandler(filters.Regex("(?i).*(play).*"), handle_play))
    app.add_handler(CallbackQueryHandler(handle_play, pattern="^menu_play$"))

    # ─── ConversationHandler: Register ───
    reg_conv = ConversationHandler(
        entry_points=[
            CommandHandler("register", handle_register),
            MessageHandler(filters.Regex("(?i).*(register).*"), handle_register),
            CallbackQueryHandler(handle_register, pattern="^menu_register$"),
        ],
        per_message=False,
        states={
            REG_CONTACT: [MessageHandler(filters.CONTACT, reg_contact),
                          MessageHandler(filters.TEXT & ~filters.COMMAND, reg_contact)],
        },
        fallbacks=[
            CommandHandler("register", handle_register),
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^Cancel$"), cancel),
        ],
    )
    app.add_handler(reg_conv, group=2)

    # ─── ConversationHandler: Deposit ───
    deposit_conv = ConversationHandler(
        entry_points=[
            CommandHandler("deposit", handle_deposit),
            MessageHandler(filters.Regex("(?i).*(deposit).*"), handle_deposit),
            CallbackQueryHandler(handle_deposit, pattern="^(menu_deposit|bal_deposit)$"),
        ],
        per_message=False,
        states={
            DEPOSIT_METHOD: [CallbackQueryHandler(choose_deposit_method, pattern="^deposit_method_(telebirr|cbe)$")],
            DEPOSIT_TELEBIRR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_telebirr_name)],
            DEPOSIT_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_amount)],
            DEPOSIT_TXN_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_txn_number)],
        },
        fallbacks=[
            CommandHandler("deposit", handle_deposit),
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^Cancel$"), cancel),
            CallbackQueryHandler(handle_deposit, pattern="^(menu_deposit|bal_deposit)$"),
        ],
    )
    app.add_handler(deposit_conv, group=3)

    # ─── ConversationHandler: Withdraw ───
    withdraw_conv = ConversationHandler(
        entry_points=[
            CommandHandler("withdraw", handle_withdraw),
            MessageHandler(filters.Regex("(?i).*(withdraw).*"), handle_withdraw),
            CallbackQueryHandler(handle_withdraw, pattern="^(menu_withdraw|bal_withdraw)$"),
        ],
        per_message=False,
        states={
            WITHDRAW_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_amount)],
            WITHDRAW_METHOD: [CallbackQueryHandler(choose_withdraw_method, pattern="^withdraw_method_(telebirr|cbe)$")],
            WITHDRAW_TELEBIRR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_telebirr_name)],
            WITHDRAW_CBE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_cbe_name)],
            WITHDRAW_CBE_ACCOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_cbe_account)],
        },
        fallbacks=[
            CommandHandler("withdraw", handle_withdraw),
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^Cancel$"), cancel),
            CallbackQueryHandler(handle_withdraw, pattern="^(menu_withdraw|bal_withdraw)$"),
        ],
    )
    app.add_handler(withdraw_conv, group=4)

    # ─── ConversationHandler: Transfer ───
    transfer_conv = ConversationHandler(
        entry_points=[
            CommandHandler("transfer", handle_transfer),
            MessageHandler(filters.Regex("(?i).*(transfer).*"), handle_transfer),
            CallbackQueryHandler(handle_transfer, pattern="^menu_transfer$")
        ],
        per_message=False,
        states={
            TRANSFER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, transfer_id)],
            TRANSFER_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, transfer_amount)],
            TRANSFER_CONFIRM: [CallbackQueryHandler(transfer_confirm, pattern="^tf_")],
        },
        fallbacks=[
            CommandHandler("transfer", handle_transfer),
            CallbackQueryHandler(handle_transfer, pattern="^menu_transfer$"),
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^Cancel$"), cancel),
        ],
    )
    app.add_handler(transfer_conv, group=5)

    # ─── ConversationHandler: Convert Bonus ───
    bonus_conv = ConversationHandler(
        entry_points=[
            CommandHandler("bonus", handle_convert_bonus),
            MessageHandler(filters.Regex("(?i).*(bonus).*"), handle_convert_bonus),
            CallbackQueryHandler(handle_convert_bonus, pattern="^menu_bonus$")
        ],
        per_message=False,
        states={
            BONUS_CONFIRM: [CallbackQueryHandler(bonus_confirm, pattern="^bonus_")],
        },
        fallbacks=[
            CommandHandler("bonus", handle_convert_bonus),
            CallbackQueryHandler(handle_convert_bonus, pattern="^menu_bonus$"),
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^Cancel$"), cancel),
        ],
    )
    app.add_handler(bonus_conv, group=6)
    app.add_handler(MessageHandler(_FRESH_TEXT_FILTER, _begin_fresh_request), group=-1)
    app.add_handler(CallbackQueryHandler(_begin_fresh_request, pattern=_FRESH_CALLBACK_PATTERN), group=-1)

    # ─── New Inline Menu Callbacks ───
    app.add_handler(CallbackQueryHandler(handle_balance, pattern="^menu_balance$"))
    app.add_handler(CallbackQueryHandler(handle_invite, pattern="^menu_invite$"))
    app.add_handler(CallbackQueryHandler(handle_instruction, pattern="^menu_instruction$"))
    app.add_handler(CallbackQueryHandler(handle_support, pattern="^menu_support$"))
    app.add_handler(CallbackQueryHandler(handle_menu_back, pattern="^menu_back$"))
    app.add_handler(CallbackQueryHandler(handle_language_menu, pattern="^menu_language$"))
    app.add_handler(CommandHandler("language", handle_language_command))
    app.add_handler(CallbackQueryHandler(handle_language_choice, pattern="^language_(en|am|om|so|ti)$"))
    app.add_handler(CallbackQueryHandler(subscription_verify, pattern="^subscription_verify$"))
    app.add_handler(CallbackQueryHandler(subscription_why, pattern="^subscription_why$"))
    app.add_handler(CallbackQueryHandler(subscription_back, pattern="^subscription_back$"))

    # ─── Admin approve/reject callbacks (fallback when ADMIN_BOT_TOKEN not set) ───
    app.add_handler(CallbackQueryHandler(admin_approve_deposit, pattern="^approve_(?!withdraw_)"))
    app.add_handler(CallbackQueryHandler(admin_reject_deposit, pattern="^reject_(?!withdraw_)"))
    app.add_handler(CallbackQueryHandler(admin_approve_withdraw, pattern="^approve_withdraw_"))
    app.add_handler(CallbackQueryHandler(admin_reject_withdraw, pattern="^reject_withdraw_"))

    logger.info("🎯 Aki Bingo Bot starting...")

    async def _handle_error(update, context):
        from telegram.error import Conflict
        if isinstance(context.error, Conflict):
            return
        logger.error(f"Unhandled exception: {context.error}", exc_info=context.error)

    app.add_error_handler(_handle_error)
    return app


def main():
    create_application().run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
