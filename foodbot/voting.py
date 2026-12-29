"""Opening an order by voting (/vote): first on the food type, then on a restaurant of that type.

When a round ends (deadline or the organizer ends it), the option with most votes wins. A tie
starts a runoff between the tied options only; if the runoff ties too, the bot picks at random.
A type with a single restaurant skips the restaurant vote. The winner opens a normal order.

Callback prefixes:
  w:<uid>:<step>:<minutes>              /vote setup wizard
  v:<action>:<vote>[:<round>[:<index>]] vote card (anyone votes, the organizer ends / cancels)
"""
import json
from html import escape

from . import db
from .common import (chunk, fmt_time, group_ok, guard, kb, mention, name, owned, reset_state,
                     safe_delete, safe_edit, send, split_categories, state, touch_user)

OTHER = "أخرى"  # restaurants without a type

DURATIONS = (5, 10, 15, 20, 30, 60)
STEPS = [
    ("type", "كم مدة التصويت على نوع الأكل؟", "⏱ تصويت النوع", DURATIONS),
    ("rest", "كم مدة التصويت على المطعم؟", "⏱ تصويت المطعم", DURATIONS),
    ("add", "بعد فتح الطلب، كم دقيقة لإضافة الطلبات؟", "⏰ وقت الإضافة", (15, 30, 45, 60, 90, 120)),
    ("close", "ومتى يُغلق الطلب بعد آخر وقت للإضافة؟", "🔒 الإغلاق بعد الإضافة", (0, 10, 15, 30)),
]


# ---------- options ----------

def categories(r):
    return split_categories(r["category"]) or [OTHER]


def type_options():
    return sorted({c for r in db.list_restaurants() for c in categories(r)})


def restaurant_options(cat):
    return [str(r["id"]) for r in db.list_restaurants() if cat in categories(r)]


def label(v, opt):
    return opt if v["status"] == "type" else db.get_restaurant(int(opt))["name"]


def tally(v):
    """[(option, [voter ids])] for the vote's current round, in option order."""
    voters = {o: [] for o in json.loads(v["options"])}
    for b in db.ballots(v["id"], v["round"]):
        if b["choice"] in voters:
            voters[b["choice"]].append(b["user_id"])
    return list(voters.items())


# ---------- card ----------

def render_vote(v, footer=None):
    if v["status"] == "type":
        out = ["🗳 <b>تصويت: ماذا نأكل اليوم؟</b>"]
    else:
        out = [f"🗳 <b>تصويت: من أي مطعم؟</b> ({escape(v['category'])})"]
    if v["runoff"]:
        out.append("⚖️ إعادة تصويت بين الخيارات المتعادلة")
    out.append(f"👤 المنظم: <b>{escape(name(v['creator_id']))}</b>")
    if not footer:
        out.append(f"⏰ ينتهي التصويت: <b>{fmt_time(v['ends_at'])}</b>")
    out.append("")
    for opt, ids in tally(v):
        who = "، ".join(escape(name(u)) for u in ids)
        out.append(f"• <b>{escape(label(v, opt))}</b>: {len(ids)}" + (f" — {who}" if who else ""))
    out += ["", footer or "اضغط على اختيارك 👇 (يمكنك تغييره قبل انتهاء الوقت)"]
    return "\n".join(out)


def vote_kb(v):
    vid, rnd = v["id"], v["round"]
    rows = chunk([(f"{label(v, opt)} ({len(ids)})", f"v:pick:{vid}:{rnd}:{i}")
                  for i, (opt, ids) in enumerate(tally(v))])
    rows.append([("⏭ إنهاء التصويت", f"v:end:{vid}:{rnd}"), ("❌ إلغاء", f"v:cancel:{vid}")])
    return kb(rows)


async def post_vote(bot, vid):
    v = db.get_vote(vid)
    m = await send(bot, v["chat_id"], render_vote(v), vote_kb(v))
    db.set_vote_msg(vid, m.message_id)


async def refresh(bot, vid):
    v = db.get_vote(vid)
    await safe_edit(bot, v["chat_id"], v["message_id"], render_vote(v), vote_kb(v))


async def close_card(bot, v, footer):
    """Freeze a finished round's card: final counts, no buttons."""
    await safe_edit(bot, v["chat_id"], v["message_id"], render_vote(v, footer))


# ---------- flow ----------
# The vote flow lives in service.py so the app and the group share it; these keep the bot's names.

async def start_round(bot, vid, status, options, minutes, cat=None, runoff=False):
    from . import service
    await service.start_round(vid, status, options, minutes, cat, runoff)


async def start_restaurant_stage(bot, vid, cat):
    from . import service
    await service.start_restaurant_stage(vid, cat)


async def finish_round(bot, vid, rnd):
    from . import service
    await service.finish_round(vid, rnd)


# ---------- /vote setup wizard ----------

def minutes_label(key, m):
    if key == "close":
        return "مع وقت الإضافة" if m == 0 else f"+{m} د"
    return f"{m} د"


def wiz_view(uid, w):
    """(text, markup) for the next unanswered step, or None when all are answered."""
    out = [f"{mention(uid)} 🗳 <b>طلب جديد بالتصويت</b>",
           "نصوّت على نوع الأكل، ثم على المطعم، ثم يُفتح الطلب تلقائياً."]
    out += [f"{summary}: {minutes_label(key, w[key])}" for key, _, summary, _ in STEPS
            if key in w and not (key == "type" and w.get("single_type"))]
    for key, question, _, choices in STEPS:
        if key not in w:
            rows = chunk([(minutes_label(key, m), f"w:{uid}:{key}:{m}") for m in choices], 3)
            rows.append([("✖️ إلغاء", f"w:{uid}:q:0")])
            return "\n".join(out + ["", f"❓ {question}"]), kb(rows)
    return None


async def cmd_vote(update, context):
    if not await guard(update):
        return
    uid, chat = update.effective_user.id, update.effective_chat.id
    active = db.active_vote(chat)
    if active:
        # move the running vote's card to the bottom of the chat
        await safe_delete(context.bot, chat, active["message_id"])
        await post_vote(context.bot, active["id"])
        return
    types = type_options()
    if not types:
        await update.effective_message.reply_text("لا توجد مطاعم بعد. أضف مطعماً ومنيو من /menu أولاً 📖")
        return
    if len(types) == 1 and len(restaurant_options(types[0])) == 1:
        await update.effective_message.reply_text("يوجد مطعم واحد فقط، افتح الطلب مباشرة بـ /new 🍽")
        return
    st = reset_state(context, chat, uid)
    w = {"type": 0, "single_type": True} if len(types) == 1 else {}
    text, markup = wiz_view(uid, w)
    m = await update.effective_message.reply_html(text, reply_markup=markup)
    st["vote"] = dict(w, msg=m.message_id)


@owned
async def on_wizard(update, context, parts):
    q = update.callback_query
    chat, uid, act = q.message.chat_id, q.from_user.id, parts[2]
    st = state(context, chat, uid)
    w = st.get("vote")
    if act == "q":
        st.clear()
        await q.answer("تم الإلغاء")
        await safe_delete(context.bot, chat, q.message.message_id)
        return
    if not w or w["msg"] != q.message.message_id or act not in {k for k, *_ in STEPS}:
        await q.answer("انتهت هذه الجلسة، ابدأ من جديد بـ /vote", show_alert=True)
        return
    await q.answer()
    w[act] = int(parts[3])
    view = wiz_view(uid, w)
    if view:
        await safe_edit(context.bot, chat, w["msg"], *view)
        return
    st.clear()
    await safe_delete(context.bot, chat, w["msg"])
    if db.active_vote(chat):
        await send(context.bot, chat, "🗳 يوجد تصويت جارٍ بالفعل — اكتب /vote لإظهاره")
        return
    types = type_options()
    vid = db.create_vote(chat, uid, w["type"], w["rest"], w["add"], w["close"])
    if len(types) == 1:
        await start_restaurant_stage(context.bot, vid, types[0])
    else:
        await start_round(context.bot, vid, "type", types, w["type"])


# ---------- vote card buttons ----------

async def on_vote(update, context):
    q = update.callback_query
    if not group_ok(update):
        await q.answer()
        return
    touch_user(q.from_user)
    parts = q.data.split(":")
    act, vid, uid = parts[1], int(parts[2]), q.from_user.id
    v = db.get_vote(vid)
    if not v or v["status"] not in ("type", "restaurant"):
        await q.answer("انتهى هذا التصويت", show_alert=True)
        return
    if act in ("end", "cancel", "cancelyes", "back") and uid != v["creator_id"]:
        await q.answer(f"هذا الزر للمنظم فقط ({name(v['creator_id'])})", show_alert=True)
        return
    if act in ("pick", "end") and int(parts[3]) != v["round"]:
        await q.answer("انتهت هذه الجولة من التصويت", show_alert=True)
        return

    if act == "pick":
        opt = json.loads(v["options"])[int(parts[4])]
        db.cast_ballot(vid, v["round"], uid, opt)
        await q.answer(f"✅ صوّتّ لـ {label(v, opt)}")
        await refresh(context.bot, vid)
    elif act == "end":
        await q.answer("⏭ تم إنهاء التصويت")
        await finish_round(context.bot, vid, v["round"])
    elif act == "cancel":
        await q.answer()
        await q.edit_message_reply_markup(kb([[("⚠️ نعم، ألغِ التصويت", f"v:cancelyes:{vid}")],
                                              [("↩️ رجوع", f"v:back:{vid}")]]))
    elif act == "cancelyes":
        from . import service
        await q.answer("تم إلغاء التصويت")
        await service.cancel_vote(uid, vid)
    elif act == "back":
        await q.answer()
        await refresh(context.bot, vid)
