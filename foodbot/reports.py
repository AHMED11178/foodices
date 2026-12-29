"""/history and /month reports."""
from collections import defaultdict
from datetime import datetime
from html import escape

from . import config, db
from .common import fmt_date, guard, money, name

MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
          "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


async def cmd_history(update, context):
    if not await guard(update):
        return
    chat, uid = update.effective_chat.id, update.effective_user.id
    orders = db.finalized_orders(chat, 10)
    if not orders:
        await update.effective_message.reply_text("📜 لا توجد طلبات معتمدة بعد")
        return
    out = ["📜 <b>آخر الطلبات</b>"]
    for o in orders:
        line = (f"#{o['id']} · {fmt_date(o['finalized_at'])} · {escape(o['restaurant'])} · "
                f"المنظم {escape(name(o['creator_id']))} · الإجمالي {money(o['total'] or 0)}")
        share = db.get_share(o["id"], uid)
        if share:
            line += f" · <b>نصيبك {money(share['total'])}</b>"
        out.append(line)
    await update.effective_message.reply_html("\n".join(out))


def month_bounds(year, month):
    start = datetime(year, month, 1, tzinfo=config.TZ)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=config.TZ)
    return int(start.timestamp()), int(end.timestamp())


def month_text(chat, year, month):
    title = f"{MONTHS[month - 1]} {year}"
    rows = db.shares_between(chat, *month_bounds(year, month))
    if not rows:
        return f"📅 لا توجد طلبات معتمدة في {title}"
    per_user = defaultdict(int)
    per_restaurant = defaultdict(set)
    for r in rows:
        per_user[r["user_id"]] += r["total"]
        per_restaurant[r["restaurant"]].add(r["order_id"])
    order_count = len({r["order_id"] for r in rows})
    out = [f"📅 <b>ملخص {title}</b>",
           f"🧾 عدد الطلبات: {order_count}",
           f"💰 إجمالي الصرف: {money(sum(per_user.values()))}",
           "", "👤 صرف كل شخص:"]
    ranked = sorted(per_user.items(), key=lambda kv: -kv[1])
    out += [f"{i}. {escape(name(u))}: {money(v)}" for i, (u, v) in enumerate(ranked, 1)]
    out += ["", "🏆 أكثر المطاعم طلباً:"]
    top = sorted(per_restaurant.items(), key=lambda kv: -len(kv[1]))[:5]
    out += [f"{i}. {escape(r)}: {len(ids)} طلب" for i, (r, ids) in enumerate(top, 1)]
    return "\n".join(out)


async def cmd_month(update, context):
    if not await guard(update):
        return
    now = datetime.now(config.TZ)
    await update.effective_message.reply_html(month_text(update.effective_chat.id, now.year, now.month))
