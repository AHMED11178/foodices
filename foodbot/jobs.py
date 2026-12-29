"""Scheduled jobs: order and vote timers, reading offer channels, daily debt reminder, monthly summary.

Order and vote timers are driven by a frequent tick that reads the database, so they
survive bot restarts.
"""
from collections import defaultdict
from datetime import datetime
from html import escape

from . import config, db, ledger, offers, reports, service
from .common import mention, money, name, send


async def tick(context):
    await service.tick()


async def read_offers(context):
    await offers.refresh()


def _target_chat():
    return config.GROUP_ID or db.last_chat_id()


async def debt_reminder(context):
    await service.debt_reminder()
    chat = _target_chat()
    if not chat or not config.GROUP_FEATURES:
        return
    owes = defaultdict(list)
    for d, c, a in ledger.pair_net(db.obligations(chat), db.confirmed_payments(chat)):
        owes[d].append((c, a))
    if not owes:
        return
    out = ["🔔 <b>تذكير بالمستحقات</b>"]
    for d, debts in owes.items():
        detail = "، ".join(f"{escape(name(c))} {money(a)}" for c, a in debts)
        out.append(f"• {mention(d)}: {money(sum(a for _, a in debts))} ← {detail}")
    out.append("\nبعد الدفع: /balance ← 💸 دفعت")
    await send(context.bot, chat, "\n".join(out))


async def monthly_summary(context):
    await service.monthly_summary()
    chat = _target_chat()
    if not chat or not config.GROUP_FEATURES:
        return
    now = datetime.now(config.TZ)
    year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    await send(context.bot, chat, reports.month_text(chat, year, month))
