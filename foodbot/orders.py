"""Order lifecycle: /new wizard, order card, item picker, my items, bill editor, finalize.

Callback prefixes:
  o:<action>:<order>            order card buttons (anyone / creator)
  n:<uid>:<action>[:arg]        new-order wizard
  p:<uid>:<action>:<order>[:x]  item picker
  i:<uid>:<action>:<line|order> my items
  b:<uid>:<action>:<line|order> bill editor (creator)
"""
from html import escape

from . import config, db, ledger
from .common import (amount, ask, awaits, chunk, fee_text, fmt_time, group_ok, guard, kb, mention,
                     money, name, owned, parse_amount, parse_clock, parse_item_line, reset_state,
                     round_up_minute, safe_delete, safe_edit, send, state, touch_user)

STATUS = {
    "open": "🟢 مفتوح للإضافة",
    "locked": "🟡 توقفت الإضافة — المنظم يتواصل مع المطعم",
    "closed": "🔒 مغلق — بانتظار اعتماد الفاتورة",
    "finalized": "✅ تم اعتماد الفاتورة",
    "cancelled": "❌ ملغي",
}


# ---------- rendering ----------

def item_label(line):
    return line["item_name"] + (f" ({line['variant_name']})" if line["variant_name"] else "")


def line_text(line):
    s = f"{line['qty']}× {escape(item_label(line))} — {money(line['unit_price'] * line['qty'])}"
    if not line["available"]:
        s = f"<s>{s}</s> ⛔ غير متوفر"
    if line["note"]:
        s += f"\n      📝 {escape(line['note'])}"
    return s


def group_lines(lines):
    out = {}
    for line in lines:
        out.setdefault(line["user_id"], []).append(line)
    return out


def is_shared(o):
    """Headcount restaurant: people only pick an item; the bill total is split equally."""
    return bool(db.get_restaurant(o["restaurant_id"])["shared"])


def split_for(oid):
    o = db.get_order(oid)
    lines = db.get_lines(oid)
    if is_shared(o):
        users = [l["user_id"] for l in lines if l["available"]]
        return ledger.split_shared(users, o["bill_total"] or 0, o["delivery_fee"], o["service_fee"])
    shared = accepted_partners(oid)
    lines = [(l["user_id"], l["unit_price"], l["qty"], l["available"], shared.get(l["id"], ())) for l in lines]
    return ledger.split_order(lines, o["delivery_fee"], o["service_fee"])


def accepted_partners(oid):
    """{line_id: [people sharing that dish who said yes]}"""
    out = {}
    for p in db.order_partners(oid):
        if p["status"] == "accepted":
            out.setdefault(p["line_id"], []).append(p["user_id"])
    return out


def shared_lines(lines):
    """'🍗 دجاج شواية (3): Ali، Bob، Carol' per item; people marked absent are struck through."""
    by_item = {}
    for l in lines:
        who = escape(name(l["user_id"]))
        by_item.setdefault(l["item_name"], []).append(who if l["available"] else f"<s>{who}</s>")
    return [f"🍗 <b>{escape(item)}</b> ({len(people)}): {'، '.join(people)}" for item, people in by_item.items()]


def render_card(oid):
    o = db.get_order(oid)
    r = db.get_restaurant(o["restaurant_id"])
    lines = db.get_lines(oid)
    shared = r["shared"]
    out = [
        f"🍽 <b>طلب #{oid} — {escape(r['name'])}</b>",
        f"👤 المنظم: <b>{escape(name(o['creator_id']))}</b>",
        f"⏰ آخر وقت للإضافة: <b>{fmt_time(o['add_cutoff'])}</b>",
        f"🔒 وقت الإغلاق: <b>{fmt_time(o['close_at'])}</b>",
    ]
    if shared:
        out.append("👥 الفاتورة تُقسم بالتساوي على كل من يأكل")
    else:
        out.append(f"🚚 التوصيل: {fee_text(o['delivery_fee'])}  |  🛎 الخدمة: {fee_text(o['service_fee'])}")
    out += [f"الحالة: {STATUS[o['status']]}", ""]
    by_user = group_lines(lines)
    if shared:
        eaters = len({l["user_id"] for l in lines if l["available"]})
        if not lines:
            out.append("لا أحد بعد — اضغط 🍗 سآكل معكم")
        else:
            out.append(f"👥 سيأكلون معنا ({eaters}):")
            out += shared_lines(lines)
        if o["bill_total"] and o["status"] != "finalized":
            each = f" — على كل شخص تقريباً {money(o['bill_total'] // eaters)}" if eaters else ""
            out += ["", f"💰 إجمالي الفاتورة: {money(o['bill_total'])}{each}"]
    elif not lines:
        out.append("لا توجد طلبات بعد — اضغط ➕ أضف طلبي")
    else:
        out.append(f"👥 المشاركون ({len(by_user)}):")
        for uid, ls in by_user.items():
            out.append(f"• <b>{escape(name(uid))}</b>")
            out += [f"   {line_text(l)}" for l in ls]
        items_total = sum(l["unit_price"] * l["qty"] for l in lines if l["available"])
        out += ["", f"🧾 مجموع الأصناف: {money(items_total)}"]

    if o["status"] == "finalized":
        shares = db.get_shares(oid)
        out += ["", f"💰 <b>الإجمالي: {money(sum(s['total'] for s in shares))}</b> — نصيب كل شخص:"]
        out += [f"• {escape(name(s['user_id']))}: <b>{money(s['total'])}</b>" for s in shares]
        out.append(f"📌 حوّلوا المبالغ إلى {escape(name(o['creator_id']))}")
    return "\n".join(out)


def card_kb(o):
    oid, s = o["id"], o["status"]
    if s == "open" and is_shared(o):
        return kb([
            [("🍗 سآكل معكم", f"o:add:{oid}"), ("🚪 لن آكل", f"o:leave:{oid}")],
            [("🔒 إغلاق الطلب", f"o:close:{oid}"), ("❌ إلغاء الطلب", f"o:cancel:{oid}")],
        ])
    if s == "open":
        return kb([
            [("➕ أضف طلبي", f"o:add:{oid}"), ("📋 طلباتي", f"o:my:{oid}")],
            [("🚪 انسحاب", f"o:leave:{oid}")],
            [("🔒 إغلاق الطلب", f"o:close:{oid}"), ("❌ إلغاء الطلب", f"o:cancel:{oid}")],
        ])
    if s in ("locked", "closed"):
        return kb([
            [("🧾 تعديل الفاتورة", f"o:bill:{oid}"), ("✅ اعتماد الفاتورة", f"o:fin:{oid}")],
            [("❌ إلغاء الطلب", f"o:cancel:{oid}")],
        ])
    return None


async def post_card(bot, oid, reply_to=None):
    o = db.get_order(oid)
    m = await send(bot, o["chat_id"], render_card(oid), card_kb(o), reply_to=reply_to)
    db.set_card(oid, m.message_id)


async def refresh_card(bot, oid):
    o = db.get_order(oid)
    await safe_edit(bot, o["chat_id"], o["message_id"], render_card(oid), card_kb(o))


async def notify(bot, oid, text):
    """Post a message in the order's chat as a reply to its card."""
    o = db.get_order(oid)
    await send(bot, o["chat_id"], text, reply_to=o["message_id"])


# ---------- /new wizard ----------

async def cmd_new(update, context):
    if not await guard(update):
        return
    uid, chat = update.effective_user.id, update.effective_chat.id
    rs = db.list_restaurants()
    if not rs:
        await update.effective_message.reply_text("لا توجد مطاعم بعد. أضف مطعماً ومنيو من /menu أولاً 📖")
        return
    reset_state(context, chat, uid)
    rows = chunk([(r["name"], f"n:{uid}:r:{r['id']}") for r in rs])
    rows.append([("✖️ إلغاء", f"n:{uid}:q")])
    await update.effective_message.reply_html(f"{mention(uid)} 🍽 من أي مطعم تريد فتح الطلب؟",
                                              reply_markup=kb(rows))


def wiz_text(uid, n):
    r = db.get_restaurant(n["rid"])
    out = [f"{mention(uid)} 🆕 طلب جديد من <b>{escape(r['name'])}</b>"]
    if "cutoff" in n:
        out.append(f"⏰ آخر وقت للإضافة: {fmt_time(n['cutoff'])}")
    if "close" in n:
        out.append(f"🔒 وقت الإغلاق: {fmt_time(n['close'])}")
    if "delivery" in n:
        out.append(f"🚚 التوصيل: {fee_text(n['delivery'])}")
    return "\n".join(out)


def wiz_step(uid, n):
    """(question, rows) for the next missing field, or None when everything is set."""
    p = f"n:{uid}"
    if "cutoff" not in n:
        return ("متى آخر وقت لإضافة الطلبات؟",
                chunk([(f"بعد {m} د", f"{p}:c:{m}") for m in (15, 30, 45, 60, 90, 120)], 3)
                + [[("⌨️ اكتب الوقت (مثال 12:30)", f"{p}:ct")]])
    if "close" not in n:
        return ("ومتى يُغلق الطلب نهائياً؟",
                [[("مع وقت الإضافة", f"{p}:x:0"), ("+10 د", f"{p}:x:10")],
                 [("+15 د", f"{p}:x:15"), ("+30 د", f"{p}:x:30")],
                 [("⌨️ اكتب الوقت", f"{p}:xt")]])
    if "delivery" not in n:
        return ("رسوم التوصيل؟", [[("🚚 التوصيل مجاني", f"{p}:d")], [("⌨️ اكتب رسوم التوصيل", f"{p}:dt")]])
    if "service" not in n:
        return ("رسوم الخدمة؟", [[("🛎 الخدمة مجانية", f"{p}:s")], [("⌨️ اكتب رسوم الخدمة", f"{p}:st")]])
    return None


async def wiz_next(context, chat, uid, st):
    n = st["new"]
    step = wiz_step(uid, n)
    if step is None:
        await safe_delete(context.bot, chat, n["msg"])
        st.clear()
        soon = n["cutoff"] - db.now() <= config.CUTOFF_REMINDER_MINUTES * 60
        oid = db.create_order(chat, n["rid"], uid, n["cutoff"], n["close"], n["delivery"], n["service"], soon)
        await post_card(context.bot, oid)
        return
    question, rows = step
    rows.append([("✖️ إلغاء", f"n:{uid}:q")])
    await safe_edit(context.bot, chat, n["msg"], f"{wiz_text(uid, n)}\n\n❓ {question}", kb(rows))


WIZ_PROMPTS = {
    "ct": ("new_cutoff", "اكتب آخر وقت لإضافة الطلبات، مثال: 12:30"),
    "xt": ("new_close", "اكتب وقت إغلاق الطلب، مثال: 12:45"),
    "dt": ("new_delivery", "اكتب رسوم التوصيل بالريال، مثال: 10"),
    "st": ("new_service", "اكتب رسوم الخدمة بالريال، مثال: 5"),
}


@owned
async def on_wizard(update, context, parts):
    q = update.callback_query
    chat, uid, act = q.message.chat_id, q.from_user.id, parts[2]
    st = state(context, chat, uid)
    if act == "q":
        st.clear()
        await q.answer("تم الإلغاء")
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    if act == "r":
        st.clear()
        rid = int(parts[3])
        st["new"] = {"rid": rid, "msg": q.message.message_id}
        if db.get_restaurant(rid)["shared"]:
            # the final bill total already includes everything
            st["new"].update(delivery=0, service=0)
    else:
        n = st.get("new")
        if not n or n["msg"] != q.message.message_id:
            await q.answer("انتهت هذه الجلسة، ابدأ من جديد بـ /new", show_alert=True)
            return
        if act in WIZ_PROMPTS:
            await q.answer()
            await ask(context, chat, uid, *WIZ_PROMPTS[act])
            return
        if act == "c":
            n["cutoff"] = round_up_minute(db.now() + int(parts[3]) * 60)
        elif act == "x":
            n["close"] = n["cutoff"] + int(parts[3]) * 60
        elif act == "d":
            n["delivery"] = 0
        elif act == "s":
            n["service"] = 0
    await q.answer()
    await wiz_next(context, chat, uid, st)


@awaits("new_cutoff")
async def t_new_cutoff(context, chat, uid, st, text, msg):
    if "new" not in st:
        return True
    ts = parse_clock(text)
    if not ts:
        await msg.reply_text("❗ اكتب وقتاً قادماً بهذا الشكل: 12:30")
        return False
    st["new"]["cutoff"] = ts
    await wiz_next(context, chat, uid, st)
    return True


@awaits("new_close")
async def t_new_close(context, chat, uid, st, text, msg):
    n = st.get("new")
    if not n:
        return True
    ts = parse_clock(text)
    if not ts or ts < n["cutoff"]:
        await msg.reply_text(f"❗ وقت الإغلاق يجب أن يكون بعد {fmt_time(n['cutoff'])}، مثال: 12:45")
        return False
    n["close"] = ts
    await wiz_next(context, chat, uid, st)
    return True


async def _wiz_fee(context, chat, uid, st, text, msg, key):
    if "new" not in st:
        return True
    v = parse_amount(text)
    if v is None:
        await msg.reply_text("❗ اكتب رقماً فقط، مثال: 10 (أو 0 إذا كانت مجانية)")
        return False
    st["new"][key] = v
    await wiz_next(context, chat, uid, st)
    return True


@awaits("new_delivery")
async def t_new_delivery(context, chat, uid, st, text, msg):
    return await _wiz_fee(context, chat, uid, st, text, msg, "delivery")


@awaits("new_service")
async def t_new_service(context, chat, uid, st, text, msg):
    return await _wiz_fee(context, chat, uid, st, text, msg, "service")


# ---------- /orders ----------

async def cmd_orders(update, context):
    if not await guard(update):
        return
    chat = update.effective_chat.id
    orders = db.active_orders(chat)
    if not orders:
        await update.effective_message.reply_text("لا توجد طلبات مفتوحة. افتح طلباً جديداً بـ /new 🍽")
        return
    for o in orders:
        # move the card to the bottom of the chat
        await safe_delete(context.bot, chat, o["message_id"])
        await post_card(context.bot, o["id"])


# ---------- order card buttons ----------

CREATOR_ONLY = {"close", "cancel", "cancelyes", "bill", "fin", "finyes", "back"}


async def on_card(update, context):
    q = update.callback_query
    if not group_ok(update):
        await q.answer()
        return
    touch_user(q.from_user)
    _, act, oid = q.data.split(":")
    oid, uid, chat = int(oid), q.from_user.id, q.message.chat_id
    o = db.get_order(oid)
    if not o:
        await q.answer()
        return
    if act in CREATOR_ONLY and uid != o["creator_id"]:
        await q.answer(f"هذا الزر للمنظم فقط ({name(o['creator_id'])})", show_alert=True)
        return

    if act in ("add", "my", "leave"):
        if o["status"] != "open":
            await q.answer("⛔ انتهى وقت الإضافة لهذا الطلب", show_alert=True)
            await refresh_card(context.bot, oid)
            return
        if act == "leave":
            if not db.user_lines(oid, uid):
                await q.answer("ليس لديك أصناف في هذا الطلب", show_alert=True)
                return
            db.delete_user_lines(oid, uid)
            await q.answer("🚪 تم سحب طلبك")
            await refresh_card(context.bot, oid)
            return
        await q.answer()
        st = reset_state(context, chat, uid)
        st["oid"] = oid
        if act == "add":
            m = await send(context.bot, chat, picker_text(uid, oid), items_kb(uid, oid))
            st["picker"] = m.message_id
        else:
            await send(context.bot, chat, *my_view(uid, oid))
        return

    if act == "close":
        if o["status"] not in ("open", "locked"):
            await q.answer()
            return
        db.set_status(oid, "closed")
        await q.answer("🔒 تم إغلاق الطلب")
        await refresh_card(context.bot, oid)
        await notify(context.bot, oid, f"🔒 أُغلق طلب #{oid}. {mention(uid)} راجع الفاتورة 🧾 ثم اعتمدها ✅")
    elif act == "cancel":
        await q.answer()
        await q.edit_message_reply_markup(kb([[("⚠️ نعم، ألغِ الطلب", f"o:cancelyes:{oid}")],
                                               [("↩️ رجوع", f"o:back:{oid}")]]))
    elif act == "cancelyes":
        if o["status"] in ("finalized", "cancelled"):
            await q.answer()
            return
        db.set_status(oid, "cancelled")
        await q.answer("تم إلغاء الطلب")
        await refresh_card(context.bot, oid)
        await notify(context.bot, oid, f"❌ تم إلغاء طلب #{oid}. لن يُحسب على أحد شيء.")
    elif act == "back":
        await q.answer()
        await refresh_card(context.bot, oid)
    elif act == "bill":
        if o["status"] not in ("locked", "closed"):
            await q.answer()
            return
        await q.answer()
        st = reset_state(context, chat, uid)
        st["oid"] = oid
        m = await send(context.bot, chat, *bill_view(uid, oid))
        st["bill"] = m.message_id
    elif act in ("fin", "finyes") and is_shared(o) and not o["bill_total"]:
        await q.answer("أدخل إجمالي الفاتورة أولاً من 🧾 تعديل الفاتورة", show_alert=True)
    elif act == "fin":
        if not split_for(oid):
            await q.answer("لا توجد أصناف متوفرة. ألغِ الطلب بدلاً من ذلك.", show_alert=True)
            return
        await q.answer()
        await q.edit_message_reply_markup(kb([[("✅ نعم، اعتمد الفاتورة", f"o:finyes:{oid}")],
                                               [("↩️ رجوع", f"o:back:{oid}")]]))
    elif act == "finyes":
        if o["status"] not in ("locked", "closed"):
            await q.answer()
            return
        shares = split_for(oid)
        if not shares:
            await q.answer("لا توجد أصناف متوفرة", show_alert=True)
            return
        db.finalize_order(oid, shares)
        await q.answer("✅ تم الاعتماد")
        await refresh_card(context.bot, oid)
        await announce_final(context.bot, oid)


async def announce_final(bot, oid):
    o = db.get_order(oid)
    r = db.get_restaurant(o["restaurant_id"])
    shares = db.get_shares(oid)
    creator = o["creator_id"]
    out = [f"✅ تم اعتماد فاتورة طلب #{oid} — <b>{escape(r['name'])}</b>",
           f"{mention(creator)} دفع للمطعم {money(sum(s['total'] for s in shares))}", ""]
    debtors = [s for s in shares if s["user_id"] != creator]
    if debtors:
        out.append("💸 المطلوب تحويله للمنظم:")
        out += [f"• {mention(s['user_id'])}: <b>{money(s['total'])}</b>" for s in debtors]
        out.append("\nبعد التحويل: /balance ← 💸 دفعت. لن يتغير الرصيد حتى يؤكد المنظم الاستلام.")
    else:
        out.append("لا توجد مستحقات — المنظم هو المشارك الوحيد.")
    await notify(bot, oid, "\n".join(out))


# ---------- item picker ----------

def shared_choice(oid, uid):
    mine = db.user_lines(oid, uid)
    return mine[0]["item_name"] if mine else None


def picker_text(uid, oid, header=""):
    o = db.get_order(oid)
    r = db.get_restaurant(o["restaurant_id"])
    if r["shared"]:
        choice = shared_choice(oid, uid)
        out = [f"{mention(uid)} 🍗 <b>{escape(r['name'])}</b> — طلب #{oid}"]
        if header:
            out.append(header)
        out.append(f"\nاختيارك: <b>{escape(choice)}</b>" if choice else "\nهل ستأكل معنا؟ اختر 👇")
        return "\n".join(out)
    out = [f"{mention(uid)} 🛒 منيو <b>{escape(r['name'])}</b> — طلب #{oid}"]
    if header:
        out.append(header)
    mine = db.user_lines(oid, uid)
    if mine:
        out.append("\nطلباتك:")
        out += [f"• {line_text(l)}" for l in mine]
    out.append("\nاختر صنفاً 👇")
    return "\n".join(out)


def items_kb(uid, oid):
    o = db.get_order(oid)
    p = f"p:{uid}"
    if is_shared(o):
        choice = shared_choice(oid, uid)
        rows = [[(("✅ " if it["name"] == choice else "") + it["name"], f"{p}:i:{oid}:{it['id']}")]
                for it, _ in db.list_items(o["restaurant_id"])]
        rows.append([("🚪 لن آكل", f"{p}:L:{oid}"), ("✅ تم", f"{p}:d:{oid}")])
        return kb(rows)
    buttons = []
    for it, vs in db.list_items(o["restaurant_id"]):
        if not vs:
            continue
        lo, hi = vs[0]["price"], max(v["price"] for v in vs)
        price = amount(lo) if lo == hi else f"{amount(lo)}-{amount(hi)}"
        buttons.append((f"{it['name']} · {price}", f"{p}:i:{oid}:{it['id']}"))
    rows = chunk(buttons)
    rows.append([("✍️ صنف من خارج المنيو", f"{p}:c:{oid}")])
    rows.append([("✅ تم", f"{p}:d:{oid}")])
    return kb(rows)


def draft_label(d):
    s = d["name"] + (f" ({d['variant']})" if d.get("variant") else "")
    if "price" in d:
        s += f" · {money(d['price'])}"
    if "qty" in d:
        s = f"{d['qty']}× " + s
    return escape(s)


async def show_items(context, chat, uid, oid, header=""):
    st = state(context, chat, uid)
    await safe_edit(context.bot, chat, st.get("picker"), picker_text(uid, oid, header), items_kb(uid, oid))


async def show_draft(context, chat, uid, oid, question, rows):
    st = state(context, chat, uid)
    rows.append([("⬅️ رجوع", f"p:{uid}:b:{oid}")])
    await safe_edit(context.bot, chat, st.get("picker"),
                    f"{mention(uid)} 🛒 {draft_label(st['draft'])}\n\n{question}", kb(rows))


async def show_qty(context, chat, uid, oid):
    rows = chunk([(str(i), f"p:{uid}:q:{oid}:{i}") for i in range(1, 7)], 3)
    await show_draft(context, chat, uid, oid, "كم الكمية؟", rows)


async def commit_draft(context, chat, uid, st, note):
    oid = st.get("oid")
    d = st.pop("draft", None)
    if not oid or not d or "qty" not in d:
        return
    if db.get_order(oid)["status"] != "open":
        await safe_edit(context.bot, chat, st.get("picker"), "⛔ انتهى وقت الإضافة لهذا الطلب")
        return
    db.add_line(oid, uid, d["name"], d.get("variant", ""), d["price"], d["qty"], note, d.get("custom", False))
    db.confirm_user(oid, uid)  # adding from the group card is already an explicit choice
    await refresh_card(context.bot, oid)
    await show_items(context, chat, uid, oid, f"✅ أُضيف: {draft_label(d)}")


@owned
async def on_picker(update, context, parts):
    q = update.callback_query
    chat, uid, act, oid = q.message.chat_id, q.from_user.id, parts[2], int(parts[3])
    st = state(context, chat, uid)
    if act == "d":
        await q.answer("👍 تم")
        st.pop("draft", None)
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    if db.get_order(oid)["status"] != "open":
        await q.answer("⛔ انتهى وقت الإضافة لهذا الطلب", show_alert=True)
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    st["oid"], st["picker"] = oid, q.message.message_id
    d = st.get("draft")

    if is_shared(db.get_order(oid)) and act in ("i", "L"):
        it = db.get_item(int(parts[4])) if act == "i" else None
        db.delete_user_lines(oid, uid)
        if it:
            db.add_line(oid, uid, it["name"], "", 0, 1, "", False)
            db.confirm_user(oid, uid)
        await q.answer("✅ تم تسجيلك" if it else "🚪 لن تُحسب معنا")
        await refresh_card(context.bot, oid)
        await show_items(context, chat, uid, oid)
        return

    if act == "i":
        it = db.get_item(int(parts[4]))
        vs = db.list_variants(it["id"]) if it else []
        if not vs:
            await q.answer("هذا الصنف لم يعد موجوداً", show_alert=True)
            await show_items(context, chat, uid, oid)
            return
        await q.answer()
        st["draft"] = {"name": it["name"]}
        if len(vs) == 1:
            st["draft"].update(variant=vs[0]["name"], price=vs[0]["price"])
            await show_qty(context, chat, uid, oid)
        else:
            rows = chunk([(f"{v['name'] or '—'} · {amount(v['price'])}", f"p:{uid}:v:{oid}:{v['id']}")
                          for v in vs])
            await show_draft(context, chat, uid, oid, "اختر الحجم / النوع:", rows)
        return

    await q.answer()
    if act == "b":
        st.pop("draft", None)
        await show_items(context, chat, uid, oid)
    elif act == "c":
        await ask(context, chat, uid, "custom", "اكتب اسم الصنف وسعره للحبة، مثال: <b>بطاطس كبير 9</b>")
    elif not d:
        # session lost (e.g. bot restarted) — start over from the list
        await show_items(context, chat, uid, oid)
    elif act == "v":
        v = db.get_variant(int(parts[4]))
        if not v:
            await show_items(context, chat, uid, oid)
            return
        d.update(variant=v["name"], price=v["price"])
        await show_qty(context, chat, uid, oid)
    elif act == "q":
        d["qty"] = int(parts[4])
        await show_draft(context, chat, uid, oid, "أي ملاحظة؟ (مثال: بدون بصل)",
                         [[("✅ بدون ملاحظة", f"p:{uid}:n:{oid}"), ("📝 أضف ملاحظة", f"p:{uid}:t:{oid}")]])
    elif act == "n":
        await commit_draft(context, chat, uid, st, "")
    elif act == "t":
        await ask(context, chat, uid, "note", f"اكتب ملاحظتك على <b>{draft_label(d)}</b>")


@awaits("custom")
async def t_custom(context, chat, uid, st, text, msg):
    parsed = parse_item_line(text)
    if not parsed or len(parsed[1]) != 1:
        await msg.reply_text("❗ اكتب الاسم ثم السعر، مثال: بطاطس كبير 9")
        return False
    item, [(variant, price)] = parsed
    st["draft"] = {"name": item, "variant": variant, "price": price, "custom": True}
    await show_qty(context, chat, uid, st["oid"])
    return True


@awaits("note")
async def t_note(context, chat, uid, st, text, msg):
    await commit_draft(context, chat, uid, st, text[:200])
    return True


# ---------- my items ----------

def my_view(uid, oid):
    lines = db.user_lines(oid, uid)
    out = [f"{mention(uid)} 📋 طلباتك في طلب #{oid}:"]
    rows = []
    if not lines:
        out.append("لا يوجد شيء بعد.")
    for i, l in enumerate(lines, 1):
        out.append(f"{i}. {line_text(l)}")
        rows.append([(f"➖ {i}", f"i:{uid}:-:{l['id']}"), (f"➕ {i}", f"i:{uid}:+:{l['id']}"),
                     (f"🗑 {i}", f"i:{uid}:x:{l['id']}")])
    if lines:
        out.append(f"\nمجموع أصنافك: {money(sum(l['unit_price'] * l['qty'] for l in lines))} "
                   "(بدون التوصيل والخدمة)")
    rows.append([("➕ أضف صنفاً", f"i:{uid}:a:{oid}"), ("✅ تم", f"i:{uid}:d:{oid}")])
    return "\n".join(out), kb(rows)


@owned
async def on_my(update, context, parts):
    q = update.callback_query
    chat, uid, act, ref = q.message.chat_id, q.from_user.id, parts[2], int(parts[3])
    if act == "d":
        await q.answer("👍")
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    if act == "a":
        oid = ref
    else:
        line = db.get_line(ref)
        if not line or line["user_id"] != uid:
            await q.answer("هذا الصنف لم يعد موجوداً")
            return
        oid = line["order_id"]
    if db.get_order(oid)["status"] != "open":
        await q.answer("⛔ انتهى وقت التعديل على هذا الطلب", show_alert=True)
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    await q.answer()
    if act == "a":
        st = reset_state(context, chat, uid)
        st["oid"], st["picker"] = oid, q.message.message_id
        await show_items(context, chat, uid, oid)
        return
    if act == "+":
        db.set_line_qty(ref, line["qty"] + 1)
    elif act == "-" and line["qty"] > 1:
        db.set_line_qty(ref, line["qty"] - 1)
    else:
        db.delete_line(ref)
    await safe_edit(context.bot, chat, q.message.message_id, *my_view(uid, oid))
    await refresh_card(context.bot, oid)


# ---------- bill editor (creator) ----------

def shared_bill_view(uid, oid):
    o = db.get_order(oid)
    lines = db.get_lines(oid)
    total = o["bill_total"]
    out = [f"{mention(uid)} 🧾 فاتورة طلب #{oid}",
           f"💰 إجمالي الفاتورة: <b>{money(total) if total else 'لم يُحدد بعد'}</b>", ""]
    out += shared_lines(lines)
    rows = []
    for i, l in enumerate(lines, 1):
        out.append(f"{i}. {escape(name(l['user_id']))} — {escape(l['item_name'])}"
                   + ("" if l["available"] else " ⛔ لم يأكل"))
        toggle = f"⛔ {i} لم يأكل" if l["available"] else f"↩️ {i} أكل"
        rows.append([(toggle, f"b:{uid}:a:{l['id']}")])
    shares = split_for(oid)
    if total and shares:
        out += ["", f"👥 على كل شخص: {money(min(s['total'] for s in shares.values()))}"
                    + (" تقريباً" if len({s['total'] for s in shares.values()}) > 1 else "")]
    rows.insert(0, [("💰 إدخال إجمالي الفاتورة", f"b:{uid}:t:{oid}")])
    rows.append([("✅ تم", f"b:{uid}:q:{oid}")])
    return "\n".join(out), kb(rows)


def bill_view(uid, oid):
    o = db.get_order(oid)
    if is_shared(o):
        return shared_bill_view(uid, oid)
    lines = db.get_lines(oid)
    out = [f"{mention(uid)} 🧾 تعديل فاتورة طلب #{oid}",
           f"🚚 التوصيل: {fee_text(o['delivery_fee'])}  |  🛎 الخدمة: {fee_text(o['service_fee'])}", ""]
    rows = []
    for i, l in enumerate(lines, 1):
        out.append(f"{i}. <b>{escape(name(l['user_id']))}</b>: {line_text(l)}")
        toggle = f"⛔ {i} غير متوفر" if l["available"] else f"↩️ {i} متوفر"
        rows.append([(f"💲 سعر {i}", f"b:{uid}:p:{l['id']}"), (toggle, f"b:{uid}:a:{l['id']}")])
    shares = split_for(oid)
    if shares:
        out += ["", "💰 التقسيم الحالي:"]
        out += [f"• {escape(name(u))}: {money(s['total'])}" for u, s in shares.items()]
    rows.append([("🚚 التوصيل", f"b:{uid}:d:{oid}"), ("🛎 الخدمة", f"b:{uid}:s:{oid}")])
    rows.append([("✅ تم", f"b:{uid}:q:{oid}")])
    return "\n".join(out), kb(rows)


async def refresh_bill(context, chat, uid, oid):
    st = state(context, chat, uid)
    await safe_edit(context.bot, chat, st.get("bill"), *bill_view(uid, oid))
    await refresh_card(context.bot, oid)


@owned
async def on_bill(update, context, parts):
    q = update.callback_query
    chat, uid, act, ref = q.message.chat_id, q.from_user.id, parts[2], int(parts[3])
    if act == "q":
        await q.answer("👍")
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    if act in ("p", "a"):
        line = db.get_line(ref)
        if not line:
            await q.answer()
            return
        oid = line["order_id"]
    else:
        oid = ref
    o = db.get_order(oid)
    if o["creator_id"] != uid or o["status"] not in ("locked", "closed"):
        await q.answer("لا يمكن تعديل هذه الفاتورة الآن", show_alert=True)
        return
    await q.answer()
    st = state(context, chat, uid)
    st["oid"], st["bill"] = oid, q.message.message_id
    if act == "a":
        db.toggle_line(ref)
        await refresh_bill(context, chat, uid, oid)
    elif act == "p":
        await ask(context, chat, uid, "bill_price",
                  f"اكتب السعر الجديد للحبة من <b>{escape(item_label(line))}</b> "
                  f"(الحالي {money(line['unit_price'])})", line=ref)
    elif act == "t":
        await ask(context, chat, uid, "bill_total", "اكتب إجمالي الفاتورة كاملة بالريال (شامل التوصيل)")
    elif act == "d":
        await ask(context, chat, uid, "bill_fee", "اكتب رسوم التوصيل (0 = مجاني)", fee="delivery_fee")
    elif act == "s":
        await ask(context, chat, uid, "bill_fee", "اكتب رسوم الخدمة (0 = مجانية)", fee="service_fee")


def _bill_editable(st, uid):
    o = db.get_order(st.get("oid") or 0)
    return o and o["creator_id"] == uid and o["status"] in ("locked", "closed")


@awaits("bill_price")
async def t_bill_price(context, chat, uid, st, text, msg):
    if not _bill_editable(st, uid):
        return True
    v = parse_amount(text)
    if v is None:
        await msg.reply_text("❗ اكتب رقماً فقط، مثال: 18")
        return False
    db.set_line_price(st["line"], v)
    await refresh_bill(context, chat, uid, st["oid"])
    return True


@awaits("bill_total")
async def t_bill_total(context, chat, uid, st, text, msg):
    if not _bill_editable(st, uid):
        return True
    v = parse_amount(text)
    if not v:
        await msg.reply_text("❗ اكتب المبلغ رقماً، مثال: 240")
        return False
    db.set_bill_total(st["oid"], v)
    await refresh_bill(context, chat, uid, st["oid"])
    return True


@awaits("bill_fee")
async def t_bill_fee(context, chat, uid, st, text, msg):
    if not _bill_editable(st, uid):
        return True
    v = parse_amount(text)
    if v is None:
        await msg.reply_text("❗ اكتب رقماً فقط، مثال: 10 (أو 0)")
        return False
    db.set_fee(st["oid"], st["fee"], v)
    await refresh_bill(context, chat, uid, st["oid"])
    return True
