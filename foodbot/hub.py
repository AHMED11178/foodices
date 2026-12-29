"""Where app events go: push notifications always, and the group chat while GROUP_FEATURES is on.

Group posting reuses the bot's own cards, so the group looks the same whether an action came
from the app or from a button in the chat. A failure in the group never breaks the app action.
"""
import logging
import re

from . import config, push
from .common import speaking

log = logging.getLogger(__name__)

bot = None  # set by main.post_init


def group_on():
    return config.GROUP_FEATURES and bot is not None


async def _group(coro_fn, *args):
    if not group_on():
        return
    try:
        with speaking("ar"):  # the group is Arabic, even when someone using the app in English acted
            await coro_fn(bot, *args)
    except Exception:
        log.exception("group mirror failed")


async def notify(title, body, url="/", users=None, exclude=(), group_html=None, oid=None, ttl=3600, sound="chime"):
    """Push to users (None = everyone) and post group_html in the group (as a reply to the order card).
    title / body: a text or (Arabic, English), see push.send. group_html is always Arabic."""
    from . import common, db, orders
    await push.send(users, title, body, url, exclude, ttl, sound)
    if group_html:
        if oid and db.get_order(oid)["message_id"]:
            await _group(orders.notify, oid, group_html)
        else:
            await _group(lambda b, t: common.send(b, db.get_order(oid)["chat_id"] if oid else config.GROUP_ID, t),
                         group_html)


_main_app = {"at": 0, "on": False}


async def main_app_on():
    """Is the bot's Mini App set up in BotFather? Checked at most every 10 minutes."""
    from . import db
    if bot is not None and db.now() - _main_app["at"] > 600:
        _main_app["at"] = db.now()
        try:
            me = await bot.get_me()
            _main_app["on"] = bool(getattr(me, "has_main_web_app", None) or me.api_kwargs.get("has_main_web_app"))
        except Exception:
            log.info("could not check the bot's Mini App")
    return _main_app["on"]


def start_param(path):
    """"/#/order/6" -> "order_6": what the Mini App link carries so the app opens on that page."""
    return "_".join(re.findall(r"[A-Za-z0-9]+", path))[:60]


async def app_link(path="/"):
    """A link that opens the app signed in: the Mini App inside Telegram when it's set up, else the website."""
    if APP_HTTPS() and bot is not None and await main_app_on():
        param = start_param(path)
        return f"https://t.me/{bot.username}?startapp={param or 'home'}"
    return config.APP_URL + path


def APP_HTTPS():
    return config.APP_URL.startswith("https://")


def app_button(label, path="/"):
    """Private chats: a button that opens the app inside Telegram, already signed in.
    Never the bare "/": a phone that saved a foreign page from that address would keep showing it."""
    from telegram import InlineKeyboardButton, WebAppInfo
    if APP_HTTPS():
        param = start_param(path)
        return InlineKeyboardButton(label, web_app=WebAppInfo(f"{config.APP_URL}/?go={param or 'home'}"))
    return InlineKeyboardButton(label, url=config.APP_URL + path)


async def announce(chat_id, html, path="/"):
    """One message in the group with a button to the app, for people who are not on the app yet."""
    if not config.GROUP_ANNOUNCE or group_on() or bot is None or not chat_id:
        return
    if config.TEST_MODE:
        chat_id, html = config.TEST_USER, "🧪 [رسالة الجروب]\n" + html
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from . import common
    mini = await main_app_on()
    text = html + ("\n\n📲 لو تبي تشارك معنا اضغط «افتح التطبيق» ويفتح لك على طول."
                   if mini else "\n\n📲 لو تبي تشارك معنا: افتح التطبيق، سجّل دخول بتيليجرام، "
                                "ونزّله على جوالك من زر المشاركة ← «إضافة إلى الشاشة الرئيسية».")
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("📲 افتح التطبيق", url=await app_link(path))]])
    try:
        await common.send(bot, chat_id, text, markup)
    except Exception:
        log.exception("group announcement failed")


async def direct(uid, html, button=None, path="/"):
    """A private Telegram message from the bot (people started it to sign in). Failures are ignored."""
    if bot is None:
        return
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from . import common
    if config.TEST_MODE:
        html = f"🧪 [→ {common.escape(common.name(uid))}]\n" + html
        uid = config.TEST_USER
    markup = InlineKeyboardMarkup([[app_button(button, path)]]) if button else None
    try:
        await common.send(bot, uid, html, markup)
    except Exception:
        log.info("could not message %s directly", uid)


async def order_opened(oid):
    from . import orders
    await _group(orders.post_card, oid)


async def order_changed(oid):
    from . import db, orders
    if db.get_order(oid)["message_id"]:
        await _group(orders.refresh_card, oid)


async def vote_round_started(vid):
    from . import voting
    await _group(voting.post_vote, vid)


async def vote_changed(vid):
    from . import db, voting
    if db.get_vote(vid)["message_id"]:
        await _group(voting.refresh, vid)


async def vote_round_closed(v, footer):
    from . import voting
    if v["message_id"]:
        await _group(voting.close_card, v, footer)
