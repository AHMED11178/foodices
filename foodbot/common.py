"""Shared helpers: formatting, parsing, per-user input state, Telegram wrappers."""
import contextlib
import functools
import logging
import re
from contextvars import ContextVar
from datetime import datetime
from html import escape

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, ReplyParameters
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError

from . import config, db

log = logging.getLogger(__name__)
HTML = ParseMode.HTML

# Arabic-Indic digits, Arabic decimal separator and Arabic comma
_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩٫،", "0123456789.,")
_NUM = r"\d+(?:\.\d+)?"
_CURRENCY_WORDS = re.compile(r"(ريال|ر\.س|رس|sar)", re.IGNORECASE)


def normalize(text):
    return text.translate(_AR).strip()


# ---------- app language ----------
# The app sends X-Lang (ar | en) with every request; the web middleware puts it here for that request.
# Everything else (the bot, the group, timers) never sets it, so it stays Arabic.

LANG = ContextVar("lang", default="ar")


def lang():
    return LANG.get()


def tr(ar, en):
    """The wording for the current request's language."""
    return en if LANG.get() == "en" else ar


def loc(row, col):
    """row[col + "_en"] for an English request when it is filled in, else row[col] (the Arabic)."""
    if LANG.get() == "en" and col + "_en" in row.keys() and row[col + "_en"]:
        return row[col + "_en"]
    return row[col]


@contextlib.contextmanager
def speaking(lng):
    tok = LANG.set(lng)
    try:
        yield
    finally:
        LANG.reset(tok)


def both(ar, en):
    """(ar(), en()), each built with its language current: a push text for recipients of either language."""
    with speaking("ar"):
        a = ar()
    with speaking("en"):
        return a, en()


# ---------- money & time ----------

def amount(h):
    """Halalas -> '12' or '12.50'."""
    return str(h // 100) if h % 100 == 0 else f"{h / 100:.2f}"


def money(h):
    return f"{amount(h)} {config.CURRENCY}"


def app_money(h):
    """money() in the app's language (Telegram text keeps money())."""
    return f"{amount(h)} {tr(config.CURRENCY, 'SAR')}"


def signed(h):
    return f"+{money(h)}" if h > 0 else money(h)


def fee_text(h):
    return "مجاني" if not h else money(h)


def parse_amount(text):
    """'12.5' / '١٢٫٥' / '12 ريال' -> 1250 halalas, or None."""
    t = _CURRENCY_WORDS.sub("", normalize(text)).strip().replace(",", ".")
    if not re.fullmatch(_NUM, t):
        return None
    v = round(float(t) * 100)
    return v if v <= 10_000_000 else None


def parse_item_line(line):
    """One menu line -> (name, [(variant, price)]) or None.

    'بيبسي 3'  |  'شاورما: صغير 12، كبير 18'  |  'عصير: 7'
    """
    line = _CURRENCY_WORDS.sub("", normalize(line)).strip()
    if not line:
        return None
    if ":" in line:
        name, rest = (p.strip() for p in line.split(":", 1))
        variants = []
        for part in re.split(r"[,|/]", rest):
            part = part.strip()
            if not part:
                continue
            m = re.fullmatch(rf"(.*?)\s*({_NUM})", part)
            if not m:
                return None
            variants.append((m.group(1).strip(), round(float(m.group(2)) * 100)))
        return (name, variants) if name and variants else None
    m = re.fullmatch(rf"(.+?)\s+({_NUM})", line)
    if not m:
        return None
    return m.group(1).strip(), [("", round(float(m.group(2)) * 100))]


def split_categories(text):
    """'رز ودجاج، مشاوي' -> ['رز ودجاج', 'مشاوي']. A restaurant can have several food types."""
    return [c.strip() for c in re.split(r"[،,]", text or "") if c.strip()]


def fmt_time(ts):
    return datetime.fromtimestamp(ts, config.TZ).strftime("%H:%M")


def fmt_date(ts):
    return datetime.fromtimestamp(ts, config.TZ).strftime("%d/%m")


def parse_clock(text):
    """'12:30' -> next future timestamp at that time today ('1:30' may mean 13:30). None if invalid/past."""
    t = normalize(text).replace(".", ":")
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if h > 23 or mi > 59:
        return None
    now = datetime.now(config.TZ)
    for hh in (h, h + 12) if h < 12 else (h,):
        dt = now.replace(hour=hh, minute=mi, second=0, microsecond=0)
        if dt > now:
            return int(dt.timestamp())
    return None


def round_up_minute(ts):
    return (ts + 59) // 60 * 60


# ---------- people ----------

def name(uid):
    u = db.get_user(uid)
    return u["name"] if u else str(uid)


def mention(uid):
    """Clickable name; notifies the person when sent in a new message."""
    return f'<a href="tg://user?id={uid}">{escape(name(uid))}</a>'


def touch_user(user):
    db.upsert_user(user.id, user.full_name, user.username)


# ---------- keyboards ----------

def kb(rows):
    """[[(label, callback_data), ...], ...] -> InlineKeyboardMarkup."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t, callback_data=d) for t, d in row] for row in rows if row])


def chunk(xs, n=2):
    return [xs[i:i + n] for i in range(0, len(xs), n)]


# ---------- per-user input state ----------
# Keyed by (chat_id, user_id). Holds what the user is in the middle of
# (wizard data, picker message id, draft item) and which text reply we wait for.

def state(context, chat_id, uid):
    return context.application.bot_data.setdefault("st", {}).setdefault((chat_id, uid), {})


def reset_state(context, chat_id, uid):
    st = state(context, chat_id, uid)
    st.clear()
    return st


AWAIT = {}


def awaits(kind):
    """Register a handler for a typed reply: fn(context, chat_id, uid, st, text, msg) -> accepted?"""
    def deco(fn):
        AWAIT[kind] = fn
        return fn
    return deco


async def ask(context, chat_id, uid, kind, text, **extra):
    st = state(context, chat_id, uid)
    st.update(extra)
    st["await"] = kind
    m = await context.bot.send_message(
        chat_id, f"{mention(uid)} {text}\n<i>(رُد على هذه الرسالة، أو /cancel للإلغاء)</i>",
        parse_mode=HTML, reply_markup=ForceReply(selective=True))
    st["prompt_id"] = m.message_id


async def on_text(update, context):
    msg = update.effective_message
    if not msg or not msg.text or not group_ok(update):
        return
    uid, chat = update.effective_user.id, msg.chat_id
    st = state(context, chat, uid)
    kind = st.get("await")
    if not kind:
        return
    touch_user(update.effective_user)
    prompt_id = st.get("prompt_id")
    if await AWAIT[kind](context, chat, uid, st, msg.text.strip(), msg):
        if st.get("await") == kind:
            st["await"] = None
            st.pop("prompt_id", None)
        await safe_delete(context.bot, chat, prompt_id)
        await safe_delete(context.bot, chat, msg.message_id)


# ---------- guards ----------

def group_ok(update):
    chat = update.effective_chat
    if chat is None or chat.type == "private":
        return False
    return config.GROUP_ID is None or chat.id == config.GROUP_ID


async def guard(update):
    """For commands: only inside the group. Replies with a hint in private chats."""
    if update.effective_chat.type == "private":
        await update.effective_message.reply_text("هذا البوت يعمل داخل مجموعة الطلبات فقط 👥")
        return False
    if not group_ok(update):
        return False
    touch_user(update.effective_user)
    return True


def owned(fn):
    """Callback data 'x:<owner_uid>:...' — only the owner may press these buttons."""
    @functools.wraps(fn)
    async def wrapper(update, context):
        q = update.callback_query
        if not group_ok(update):
            await q.answer()
            return
        parts = q.data.split(":")
        if int(parts[1]) != q.from_user.id:
            await q.answer("هذه القائمة ليست لك 🙂", show_alert=True)
            return
        touch_user(q.from_user)
        return await fn(update, context, parts)
    return wrapper


# ---------- telegram wrappers ----------

async def send(bot, chat_id, text, markup=None, reply_to=None):
    kwargs = {}
    if reply_to:
        kwargs["reply_parameters"] = ReplyParameters(reply_to, allow_sending_without_reply=True)
    return await bot.send_message(chat_id, text, parse_mode=HTML, reply_markup=markup, **kwargs)


async def safe_edit(bot, chat_id, message_id, text, markup=None):
    if not message_id:
        return
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id,
                                    parse_mode=HTML, reply_markup=markup)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            log.warning("edit failed: %s", e)


async def safe_delete(bot, chat_id, message_id):
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id, message_id)
    except TelegramError:
        pass
