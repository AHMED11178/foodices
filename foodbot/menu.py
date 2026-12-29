"""Restaurants & menu management (/menu). Anyone in the group can add, edit and delete.

Callback prefix: m:<uid>:<action>:<id>
"""
from html import escape

from . import db
from .common import (amount, ask, awaits, chunk, guard, kb, mention, owned, parse_item_line,
                     reset_state, safe_delete, safe_edit, split_categories, state)

ADD_HELP = (
    "اكتب الأصناف، كل صنف في سطر:\n"
    "<code>بيبسي 3</code>\n"
    "<code>شاورما دجاج: صغير 12، كبير 18</code>\n"
    "إذا كتبت اسم صنف موجود ستُستبدل أسعاره."
)

SHARED_HELP = (
    "اكتب الخيارات، كل خيار في سطر وبدون أسعار:\n"
    "<code>دجاج شواية</code>\n"
    "<code>دجاج على الفحم</code>"
)


def parse_lines(rid, text):
    """-> ([(name, variants, section)], [bad lines]). Headcount restaurants take bare names (price 0).
    A line starting with # names the section for the items below it."""
    shared = db.get_restaurant(rid)["shared"]
    items, bad, section = [], [], None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):  # "# مشروبات" starts a menu section for the lines after it
            section = line.lstrip("#").strip()[:30]
            continue
        parsed = (line[:60], [("", 0)]) if shared else parse_item_line(line)
        (items if parsed else bad).append((*parsed, section) if parsed else line)
    return items, bad


def list_view(uid):
    rows = chunk([(r["name"], f"m:{uid}:r:{r['id']}") for r in db.list_restaurants()])
    rows.append([("➕ مطعم جديد", f"m:{uid}:n:0"), ("✖️ إغلاق", f"m:{uid}:q:0")])
    return f"{mention(uid)} 📖 المطاعم — اختر مطعماً لعرض المنيو:", kb(rows)


def restaurant_view(uid, rid):
    r = db.get_restaurant(rid)
    out = [f"{mention(uid)} 📖 منيو <b>{escape(r['name'])}</b>"]
    if r["shared"]:
        out.append("👥 فاتورة مشتركة: كل شخص يختار فقط، والإجمالي يُقسم بالتساوي")
    out.append(f"🏷 النوع: {escape(r['category'] or 'بدون نوع')}")
    out.append("")
    items = db.list_items(rid)
    if not items:
        out.append("لا توجد أصناف بعد.")
    for it, vs in items:
        if r["shared"]:
            out.append(f"• {escape(it['name'])}")
            continue
        prices = "، ".join(f"{escape(v['name'])} {amount(v['price'])}".strip() for v in vs)
        out.append(f"• {escape(it['name'])}: {prices}")
    mode = "🍽 تحويل لمنيو بأسعار" if r["shared"] else "👥 تحويل لفاتورة مشتركة"
    rows = [[("➕ إضافة / تعديل أصناف", f"m:{uid}:a:{rid}")],
            [(mode, f"m:{uid}:s:{rid}"), ("🏷 تغيير النوع", f"m:{uid}:c:{rid}")],
            [("🗑 حذف صنف", f"m:{uid}:e:{rid}"), ("🗑 حذف المطعم", f"m:{uid}:D:{rid}")],
            [("⬅️ رجوع", f"m:{uid}:l:0")]]
    return "\n".join(out), kb(rows)


async def cmd_menu(update, context):
    if not await guard(update):
        return
    uid, chat = update.effective_user.id, update.effective_chat.id
    reset_state(context, chat, uid)
    text, markup = list_view(uid)
    await update.effective_message.reply_html(text, reply_markup=markup)


@owned
async def on_menu(update, context, parts):
    q = update.callback_query
    chat, uid, act, ref = q.message.chat_id, q.from_user.id, parts[2], int(parts[3])
    msg_id = q.message.message_id
    st = state(context, chat, uid)
    st["menu"] = msg_id
    await q.answer()

    if act == "q":
        await safe_delete(context.bot, chat, msg_id)
    elif act == "l":
        await safe_edit(context.bot, chat, msg_id, *list_view(uid))
    elif act == "r":
        await safe_edit(context.bot, chat, msg_id, *restaurant_view(uid, ref))
    elif act == "n":
        await ask(context, chat, uid, "rest_name", "اكتب اسم المطعم الجديد")
    elif act == "a":
        help_text = SHARED_HELP if db.get_restaurant(ref)["shared"] else ADD_HELP
        await ask(context, chat, uid, "menu_items", help_text, rid=ref)
    elif act == "c":
        types = sorted({c for r in db.list_restaurants() for c in split_categories(r["category"])})
        hint = f"\nالأنواع الحالية: {escape('، '.join(types))}" if types else ""
        await ask(context, chat, uid, "rest_category",
                  "اكتب نوع الأكل لهذا المطعم (يُستخدم في /vote)، مثال: برجر\n"
                  f"لأكثر من نوع افصل بينها بفاصلة، مثال: رز ودجاج، مشاوي{hint}", rid=ref)
    elif act == "s":
        db.set_shared(ref, not db.get_restaurant(ref)["shared"])
        await safe_edit(context.bot, chat, msg_id, *restaurant_view(uid, ref))
    elif act == "e":
        rows = chunk([(f"🗑 {it['name']}", f"m:{uid}:x:{it['id']}") for it, _ in db.list_items(ref)])
        rows.append([("⬅️ رجوع", f"m:{uid}:r:{ref}")])
        await safe_edit(context.bot, chat, msg_id, f"{mention(uid)} اختر الصنف الذي تريد حذفه:", kb(rows))
    elif act == "x":
        it = db.get_item(ref)
        if it:
            db.delete_item(ref)
            await safe_edit(context.bot, chat, msg_id, *restaurant_view(uid, it["restaurant_id"]))
    elif act == "D":
        r = db.get_restaurant(ref)
        await safe_edit(context.bot, chat, msg_id,
                        f"{mention(uid)} ⚠️ حذف مطعم <b>{escape(r['name'])}</b> وكل المنيو الخاص به؟",
                        kb([[("⚠️ نعم، احذف", f"m:{uid}:Y:{ref}")], [("↩️ رجوع", f"m:{uid}:r:{ref}")]]))
    elif act == "Y":
        db.delete_restaurant(ref)
        await safe_edit(context.bot, chat, msg_id, *list_view(uid))


@awaits("rest_name")
async def t_rest_name(context, chat, uid, st, text, msg):
    rest_name = text.strip()[:60]
    if not rest_name:
        return False
    if db.find_restaurant(rest_name):
        await msg.reply_text("❗ يوجد مطعم بهذا الاسم مسبقاً")
        return False
    rid = db.add_restaurant(rest_name, uid)
    await safe_edit(context.bot, chat, st.get("menu"), *restaurant_view(uid, rid))
    return True


@awaits("rest_category")
async def t_rest_category(context, chat, uid, st, text, msg):
    rid = st.get("rid")
    if not rid:
        return True
    types = [c[:30] for c in split_categories(text)]
    if not types:
        return False
    db.set_category(rid, "، ".join(types))
    await safe_edit(context.bot, chat, st.get("menu"), *restaurant_view(uid, rid))
    return True


@awaits("menu_items")
async def t_menu_items(context, chat, uid, st, text, msg):
    rid = st.get("rid")
    if not rid:
        return True
    added, updated = 0, 0
    items, bad = parse_lines(rid, text)
    for parsed in items:
        if db.upsert_item(rid, *parsed):
            updated += 1
        else:
            added += 1
    if not added and not updated:
        await msg.reply_html("❗ لم أفهم الأصناف.\n" + ADD_HELP)
        return False
    await safe_edit(context.bot, chat, st.get("menu"), *restaurant_view(uid, rid))
    report = f"✅ أُضيف {added} وعُدّل {updated} صنف"
    if bad:
        report += "\n⚠️ لم أفهم هذه الأسطر:\n" + "\n".join(f"• {escape(b)}" for b in bad)
    await context.bot.send_message(chat, report, parse_mode="HTML")
    return True
