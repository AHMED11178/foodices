"""Balances and payments (/balance, /balances).

A payment only changes balances once the receiver confirms it.

Callback prefixes:
  $:<uid>:<action>:<other_uid>   balance menu
  y:<action>:<payment>           confirm / reject / cancel a pending payment
"""
from html import escape

from . import db, ledger
from .common import (ask, awaits, group_ok, guard, kb, mention, money, name, owned, parse_amount,
                     reset_state, safe_delete, safe_edit, send, signed, state, touch_user)


def pairs(chat):
    return ledger.pair_net(db.obligations(chat), db.confirmed_payments(chat))


def owed(chat, debtor, creditor):
    return sum(a for d, c, a in pairs(chat) if d == debtor and c == creditor)


def payable(chat, debtor, creditor):
    """What can still be paid: current debt minus payments waiting for confirmation."""
    return owed(chat, debtor, creditor) - db.pending_total(chat, debtor, creditor)


def balance_view(chat, uid):
    ps = pairs(chat)
    owe = [(c, a) for d, c, a in ps if d == uid]
    due = [(d, a) for d, c, a in ps if c == uid]
    net = sum(a for _, a in due) - sum(a for _, a in owe)
    out = [f"{mention(uid)} 💼 رصيدك: <b>{signed(net)}</b>"]
    if owe:
        out += ["", "🔴 عليك:"] + [f"• لـ {escape(name(c))}: {money(a)}" for c, a in owe]
    if due:
        out += ["", "🟢 لك:"] + [f"• عند {escape(name(d))}: {money(a)}" for d, a in due]
    if not owe and not due:
        out.append("✨ لا توجد مستحقات")
    pending = db.pending_payments_for(chat, uid)
    if pending:
        out += ["", "⏳ بانتظار التأكيد:"]
        out += [f"• {escape(name(p['payer_id']))} ← {escape(name(p['payee_id']))}: {money(p['amount'])}"
                for p in pending]
    rows = [[(f"💸 دفعت لـ {name(c)}", f"$:{uid}:p:{c}")] for c, _ in owe]
    rows += [[(f"📥 استلمت من {name(d)}", f"$:{uid}:r:{d}")] for d, _ in due]
    rows.append([("✖️ إغلاق", f"$:{uid}:q:0")])
    return "\n".join(out), kb(rows)


async def cmd_balance(update, context):
    if not await guard(update):
        return
    uid, chat = update.effective_user.id, update.effective_chat.id
    reset_state(context, chat, uid)
    text, markup = balance_view(chat, uid)
    await update.effective_message.reply_html(text, reply_markup=markup)


async def cmd_balances(update, context):
    if not await guard(update):
        return
    ps = pairs(update.effective_chat.id)
    if not ps:
        await update.effective_message.reply_text("✨ لا توجد ديون حالياً، الكل خالص")
        return
    bal = sorted(ledger.net_balances(ps).items(), key=lambda kv: -kv[1])
    out = ["📊 <b>أرصدة الجميع</b>"]
    out += [f"{'🟢' if v > 0 else '🔴'} {escape(name(u))}: {signed(v)}" for u, v in bal if v]
    out += ["", "🔁 <b>تفاصيل الديون</b>"]
    out += [f"• {escape(name(d))} ← عليه لـ {escape(name(c))}: {money(a)}"
            for d, c, a in sorted(ps, key=lambda p: -p[2])]
    await update.effective_message.reply_html("\n".join(out))


# ---------- balance menu buttons ----------

@owned
async def on_money(update, context, parts):
    q = update.callback_query
    chat, uid, act, other = q.message.chat_id, q.from_user.id, parts[2], int(parts[3])
    msg_id = q.message.message_id
    st = state(context, chat, uid)
    st["money"] = msg_id

    if act == "q":
        await q.answer()
        await safe_delete(context.bot, chat, msg_id)
        return
    if act == "b":
        await q.answer()
        await safe_edit(context.bot, chat, msg_id, *balance_view(chat, uid))
        return

    paying = act in ("p", "pf", "pc")
    avail = payable(chat, uid, other) if paying else payable(chat, other, uid)
    if avail <= 0:
        await q.answer("لا يوجد مبلغ مستحق (أو هناك دفعة بانتظار التأكيد)", show_alert=True)
        await safe_edit(context.bot, chat, msg_id, *balance_view(chat, uid))
        return
    await q.answer()

    if act in ("p", "r"):
        full, custom = ("pf", "pc") if paying else ("rf", "rc")
        question = (f"💸 كم دفعت لـ {escape(name(other))}؟" if paying
                    else f"📥 كم استلمت من {escape(name(other))}؟")
        await safe_edit(context.bot, chat, msg_id, f"{mention(uid)} {question}\nالمستحق: {money(avail)}",
                        kb([[(f"كامل المبلغ {money(avail)}", f"$:{uid}:{full}:{other}")],
                            [("⌨️ مبلغ آخر", f"$:{uid}:{custom}:{other}")],
                            [("⬅️ رجوع", f"$:{uid}:b:0")]]))
    elif act == "pf":
        await create_payment(context, chat, uid, other, avail)
    elif act == "rf":
        await record_received(context, chat, uid, other, avail)
    elif act == "pc":
        await ask(context, chat, uid, "pay_amount", f"اكتب المبلغ الذي دفعته لـ {escape(name(other))}",
                  other=other)
    elif act == "rc":
        await ask(context, chat, uid, "rcv_amount", f"اكتب المبلغ الذي استلمته من {escape(name(other))}",
                  other=other)


async def create_payment(context, chat, payer, payee, amount):
    pid = db.add_payment(chat, payer, payee, amount, "pending", payer)
    st = state(context, chat, payer)
    await safe_edit(context.bot, chat, st.get("money"),
                    f"{mention(payer)} ✅ أُرسل طلب التأكيد إلى {escape(name(payee))}")
    m = await send(context.bot, chat,
                   f"💸 {mention(payer)} يقول إنه دفع <b>{money(amount)}</b> لـ {mention(payee)}\n"
                   f"⏳ بانتظار تأكيد {escape(name(payee))} — لن يتغير الرصيد قبل التأكيد.",
                   kb([[("✅ استلمت", f"y:ok:{pid}"), ("❌ لم أستلم", f"y:no:{pid}")],
                       [("🗑 إلغاء (للدافع)", f"y:del:{pid}")]]))
    db.set_payment_msg(pid, m.message_id)


async def record_received(context, chat, payee, payer, amount):
    db.add_payment(chat, payer, payee, amount, "confirmed", payee)
    st = state(context, chat, payee)
    await safe_edit(context.bot, chat, st.get("money"), *balance_view(chat, payee))
    left = owed(chat, payer, payee)
    await send(context.bot, chat,
               f"📥 {mention(payee)} أكد استلام <b>{money(amount)}</b> من {mention(payer)} ✅\n"
               f"المتبقي: {money(left) if left else 'لا شيء 🎉'}")


async def _typed_amount(context, chat, uid, st, text, msg, paying):
    other = st.get("other")
    if not other:
        return True
    v = parse_amount(text)
    avail = payable(chat, uid, other) if paying else payable(chat, other, uid)
    if not v:
        await msg.reply_text("❗ اكتب مبلغاً صحيحاً، مثال: 25")
        return False
    if v > avail:
        await msg.reply_text(f"❗ المبلغ أكبر من المستحق ({money(avail)})")
        return False
    if paying:
        await create_payment(context, chat, uid, other, v)
    else:
        await record_received(context, chat, uid, other, v)
    return True


@awaits("pay_amount")
async def t_pay_amount(context, chat, uid, st, text, msg):
    return await _typed_amount(context, chat, uid, st, text, msg, paying=True)


@awaits("rcv_amount")
async def t_rcv_amount(context, chat, uid, st, text, msg):
    return await _typed_amount(context, chat, uid, st, text, msg, paying=False)


# ---------- confirm / reject a payment ----------

async def on_payment(update, context):
    q = update.callback_query
    if not group_ok(update):
        await q.answer()
        return
    touch_user(q.from_user)
    _, act, pid = q.data.split(":")
    p = db.get_payment(int(pid))
    uid = q.from_user.id
    if not p or p["status"] != "pending":
        await q.answer("تمت معالجة هذه الدفعة مسبقاً", show_alert=True)
        return
    payer, payee, amount = p["payer_id"], p["payee_id"], p["amount"]
    if act in ("ok", "no") and uid != payee:
        await q.answer(f"التأكيد لـ {name(payee)} فقط", show_alert=True)
        return
    if act == "del" and uid != payer:
        await q.answer(f"الإلغاء لـ {name(payer)} فقط", show_alert=True)
        return
    await q.answer()
    chat = q.message.chat_id
    if act == "ok":
        db.set_payment_status(p["id"], "confirmed")
        left = owed(chat, payer, payee)
        text = (f"✅ {mention(payee)} أكد استلام <b>{money(amount)}</b> من {mention(payer)}\n"
                f"تم تحديث الأرصدة. المتبقي: {money(left) if left else 'لا شيء 🎉'}")
    elif act == "no":
        db.set_payment_status(p["id"], "rejected")
        text = (f"❌ {mention(payee)} لم يؤكد استلام {money(amount)} من {mention(payer)}.\n"
                "الرصيد لم يتغير — تواصلوا للتأكد.")
    else:
        db.set_payment_status(p["id"], "cancelled")
        text = f"🗑 ألغى {escape(name(payer))} طلب تأكيد دفع {money(amount)}."
    await safe_edit(context.bot, chat, q.message.message_id, text)
