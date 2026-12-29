import logging
import time

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import NetworkError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, Defaults, MessageHandler, filters

from . import config, db, hub, jobs, menu, money, orders, reports, voting, web
from .common import guard, on_text, reset_state, touch_user

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("foodbot")

HELP = """🍔 <b>بوت طلبات الأكل</b>

<b>الطلبات</b>
/new — فتح طلب جديد من مطعم
/vote — طلب جديد بالتصويت: نختار نوع الأكل ثم المطعم
/orders — إظهار الطلبات المفتوحة
على بطاقة الطلب: ➕ أضف طلبي · 📋 طلباتي · 🚪 انسحاب
للمنظم: 🔒 إغلاق · 🧾 تعديل الفاتورة · ✅ اعتماد · ❌ إلغاء

<b>المنيو</b>
/menu — المطاعم والأصناف (إضافة / تعديل / حذف)

<b>الحسابات</b>
/balance — رصيدك، لمن تدين، وتسجيل الدفع
/balances — أرصدة الجميع
/history — آخر الطلبات
/month — ملخص هذا الشهر

/cancel — إلغاء أي إدخال جارٍ"""

COMMANDS = [
    ("new", "فتح طلب جديد"),
    ("vote", "طلب جديد بالتصويت"),
    ("orders", "الطلبات المفتوحة"),
    ("menu", "المطاعم والمنيو"),
    ("balance", "رصيدي والدفع"),
    ("balances", "أرصدة الجميع"),
    ("history", "آخر الطلبات"),
    ("month", "ملخص الشهر"),
    ("cancel", "إلغاء الإدخال الجاري"),
    ("help", "المساعدة"),
]


async def cmd_help(update, context):
    if not await guard(update):
        return
    await update.effective_message.reply_html(HELP)


# ---------- web app sign-in ----------

MEMBER = ("creator", "administrator", "member", "restricted")


def app_button():
    """Private chat: opens the app inside Telegram, already signed in."""
    if config.APP_URL.startswith("https://"):
        return InlineKeyboardMarkup([[hub.app_button("📱 فتح التطبيق")]])
    return None


async def cmd_start(update, context):
    """/start login_<code> in a private chat signs someone in to the web app."""
    arg = context.args[0] if context.args else ""
    if update.effective_chat.type != "private" or not arg.startswith("login_"):
        if update.effective_chat.type == "private":
            await update.effective_message.reply_text(f"📱 افتح التطبيق: {config.APP_URL}",
                                                      reply_markup=app_button())
            return
        await cmd_help(update, context)
        return
    code = arg[len("login_"):]
    row = db.get_login_code(code)
    if not row or row["created_at"] < db.now() - web.LOGIN_TTL:
        await update.effective_message.reply_text("⌛ انتهت صلاحية رابط الدخول، ارجع للتطبيق واضغط دخول مرة أخرى")
        return
    await update.effective_message.reply_text(
        "🔐 هل تريد تسجيل الدخول إلى تطبيق طلبات الأكل على هذا الجهاز؟\n"
        "اضغط نعم فقط إذا كنت أنت من ضغط دخول في التطبيق الآن.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ نعم، سجّل دخولي", callback_data=f"L:{code}")]]))


async def on_login(update, context):
    q = update.callback_query
    if q.message.chat.type != "private":
        await q.answer()
        return
    code = q.data[2:]
    row = db.get_login_code(code)
    if not row or row["created_at"] < db.now() - web.LOGIN_TTL:
        await q.answer()
        await q.edit_message_text("⌛ انتهت صلاحية رابط الدخول، ارجع للتطبيق واضغط دخول مرة أخرى")
        return
    if config.GROUP_ID:
        try:
            member = await context.bot.get_chat_member(config.GROUP_ID, q.from_user.id)
            allowed = member.status in MEMBER
        except Exception:
            allowed = False
        if not allowed:
            await q.answer()
            await q.edit_message_text("⛔ التطبيق متاح فقط لأعضاء مجموعة الطلبات")
            return
    touch_user(q.from_user)
    db.confirm_login_code(code, q.from_user.id)
    await q.answer("✅")
    await q.edit_message_text("✅ تم تسجيل الدخول — ارجع إلى التطبيق", reply_markup=app_button())


async def cmd_app_only(update, context):
    """Group commands once the bot is replaced by the app."""
    if update.effective_chat.type == "private" or (config.GROUP_ID and update.effective_chat.id != config.GROUP_ID):
        return
    link = await hub.app_link()
    await update.effective_message.reply_text(f"📱 الطلبات صارت من التطبيق: {link}", reply_markup=InlineKeyboardMarkup(
        [[InlineKeyboardButton("📱 فتح التطبيق", url=link)]]))


async def cmd_chatid(update, context):
    await update.effective_message.reply_text(f"Chat ID: {update.effective_chat.id}")


async def cmd_cancel(update, context):
    if not await guard(update):
        return
    reset_state(context, update.effective_chat.id, update.effective_user.id)
    await update.effective_message.reply_text("تم الإلغاء ✅")


async def on_error(update, context):
    log.error("Error while handling update", exc_info=context.error)
    if isinstance(update, Update) and update.callback_query:
        try:
            await update.callback_query.answer("حدث خطأ، حاول مرة أخرى", show_alert=True)
        except Exception:
            pass


async def post_init(app):
    hub.bot = app.bot
    app.bot_data["web"] = await web.start()
    if config.GROUP_FEATURES:
        await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    else:
        await app.bot.delete_my_commands()
    jq = app.job_queue
    jq.run_repeating(jobs.tick, interval=30, first=5)
    jq.run_repeating(jobs.read_offers, interval=900, first=20)
    if config.DEBT_REMINDER_DAYS:
        jq.run_daily(jobs.debt_reminder, config.DEBT_REMINDER_TIME, days=config.DEBT_REMINDER_DAYS)
    jq.run_monthly(jobs.monthly_summary, config.DEBT_REMINDER_TIME, day=1)
    me = await app.bot.get_me()
    log.info("Bot @%s is running", me.username)


async def post_shutdown(app):
    runner = app.bot_data.get("web")
    if runner:
        await runner.cleanup()


def build_app():
    db.conn()
    # If the command message was deleted before we reply, send the reply as a normal message.
    defaults = Defaults(allow_sending_without_reply=True)
    app = (Application.builder().token(config.BOT_TOKEN).defaults(defaults).post_init(post_init)
           .post_shutdown(post_shutdown).build())
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_login, pattern=r"^L:"))
    app.add_handler(CommandHandler("chatid", cmd_chatid))
    if not config.GROUP_FEATURES:
        app.add_handler(MessageHandler(filters.COMMAND, cmd_app_only))
        app.add_error_handler(on_error)
        return app
    for names, fn in [
        ("help", cmd_help),
        ("cancel", cmd_cancel),
        ("new", orders.cmd_new),
        ("vote", voting.cmd_vote),
        ("orders", orders.cmd_orders),
        ("menu", menu.cmd_menu),
        ("balance", money.cmd_balance),
        ("balances", money.cmd_balances),
        ("history", reports.cmd_history),
        ("month", reports.cmd_month),
    ]:
        app.add_handler(CommandHandler(names, fn))
    for prefix, fn in [
        ("o", orders.on_card), ("n", orders.on_wizard), ("p", orders.on_picker),
        ("i", orders.on_my), ("b", orders.on_bill), ("m", menu.on_menu),
        (r"\$", money.on_money), ("y", money.on_payment),
        ("w", voting.on_wizard), ("v", voting.on_vote),
    ]:
        app.add_handler(CallbackQueryHandler(fn, pattern=rf"^{prefix}:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    return app


def main():
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is missing — copy .env.example to .env and fill it in.")
    # Telegram sometimes times out for a few minutes; starting up must wait it out instead of exiting
    while True:
        try:
            build_app().run_polling(allowed_updates=Update.ALL_TYPES)
            return
        except NetworkError as e:
            log.warning("Telegram unreachable at startup (%s), trying again in 20 seconds", e)
            time.sleep(20)


if __name__ == "__main__":
    main()
