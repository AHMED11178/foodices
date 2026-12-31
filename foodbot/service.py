"""Business actions for the web app, and the timers shared by the app and the bot.

Every action checks who may do it and raises Error with a message the app shows as is, in the request's
language (tr; the bot's own calls stay Arabic). Names come in English for an English request when they
have one (loc). Events go through hub: push notifications in each person's language (both), plus the
group chat while GROUP_FEATURES is on (always Arabic).
"""
import asyncio
import base64
import json
import logging
import os
import random
import re
from collections import defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

from . import builder, config, db, hub, ledger, menu, ocr, offers, orders, receipt, reports, voting
from .common import (app_money, both, fmt_time, lang, loc, mention, money, name, parse_amount, round_up_minute,
                     split_categories, tr)


log = logging.getLogger(__name__)


class Error(Exception):
    pass


# where a restaurant is ordered from
PLATFORMS = {"hungerstation": "هنقرستيشن", "jahez": "جاهز", "ninja": "نينجا", "locate": "لوكيت",
             "keeta": "كيتا", "toyou": "تويو", "direct": "تطبيق المطعم", "other": "أخرى"}
PLATFORMS_EN = {"hungerstation": "HungerStation", "jahez": "Jahez", "ninja": "Ninja", "locate": "Locate",
                "keeta": "Keeta", "toyou": "ToYou", "direct": "Restaurant app", "other": "Other"}
# where people can be paid
PAY_KINDS = {"stcbank": "STC Bank", "barq": "برق", "alrajhi": "الراجحي", "alinma": "الإنماء", "snb": "الأهلي", "sab": "ساب",
             "riyad": "بنك الرياض", "albilad": "البلاد", "urpay": "urpay", "other": "أخرى"}
PAY_KINDS_EN = {"stcbank": "STC Bank", "barq": "Barq", "alrajhi": "Al Rajhi", "alinma": "Alinma", "snb": "SNB (Al Ahli)",
                "sab": "SAB", "riyad": "Riyad Bank", "albilad": "Bank Albilad", "urpay": "urpay", "other": "Other"}
CASH = ("كاش 💵", "Cash 💵")
ONLINE = 300  # seconds since the last request for someone to count as online


def platforms():
    return PLATFORMS_EN if lang() == "en" else PLATFORMS


def pay_kinds():
    return PAY_KINDS_EN if lang() == "en" else PAY_KINDS


def platform_name(r):
    """The app we order from: the typed name for "other", else the app's own name."""
    if r["platform"] == "other" and r["platform_label"]:
        return loc(r, "platform_label")
    return platforms().get(r["platform"], "")


def apps(r):
    """Every app we can order this restaurant from, the main one first: [{"key", "name"}]."""
    keys = [r["platform"]] + [k for k in (r["also"] or "").split(",") if k] if r["platform"] else []
    return [{"key": k, "name": loc(r, "platform_label") if k == "other" and r["platform_label"] else platforms().get(k, "")}
            for k in keys]


def rest_name(r):
    return loc(r, "name")


def types_of(r, names=None):
    """The restaurant's food types in the request's language, in the same order as the Arabic ones.
    One English name per type for every restaurant (type_names), so filtering by type still works;
    a type without an English name stays Arabic. `names`: type_names(), when called in a loop."""
    ar = split_categories(r["category"])
    if lang() != "en":
        return ar
    own = split_categories(r["category_en"])
    names = names or type_names()
    return [names.get(t) or (own[i] if i < len(own) else t) for i, t in enumerate(ar)]


def type_names():
    """{Arabic food type: English}, from the restaurants that have both (the first one, by name, wins)."""
    out = {voting.OTHER: "Other"}
    for r in db.list_restaurants():
        for ar, en in zip(split_categories(r["category"]), split_categories(r["category_en"])):
            out.setdefault(ar, en)
    return out


def type_name(t, names=None):
    """A food type (stored and voted on in Arabic) as the app shows it."""
    if lang() != "en":
        return t
    return (names or type_names()).get(t, t)


def dish_names():
    """For English requests: what turns the Arabic dish and size names copied into orders into English.
    None for Arabic requests (nothing to look up)."""
    if lang() != "en":
        return None
    items, variants = db.english_names()
    sizes = {v["name"]: v["name_en"] for v in variants}
    sizes.update({(v["item"], v["name"]): v["name_en"] for v in variants})
    return {r["name"]: r["name_en"] for r in items}, sizes


def dish(item, variant="", names=None):
    """(item, variant) names of an order line in the request's language."""
    if names is None:
        return item, variant
    items, sizes = names
    return items.get(item, item), sizes.get((item, variant)) or sizes.get(variant) or variant if variant else ""


def method_text(method):
    """A payment's method, stored in Arabic ("كاش 💵", "الراجحي (1234)" or typed), as the app shows it."""
    if lang() != "en" or not method:
        return method
    if method == CASH[0]:
        return CASH[1]
    for k, ar in PAY_KINDS.items():
        if method == ar or method.startswith(ar + " ("):
            return PAY_KINDS_EN[k] + method[len(ar):]
    return method


def chat():
    return config.GROUP_ID or db.last_chat_id() or 0


def order_url(oid):
    return f"/#/order/{oid}"


def _order(oid):
    o = db.get_order(oid)
    if not o:
        raise Error(tr("الطلب غير موجود", "Order not found"))
    return o


def _creator(o, uid):
    if o["creator_id"] != uid:
        raise Error(tr(f"هذا للمنظم فقط ({name(o['creator_id'])})", f"Only the organizer can do this ({name(o['creator_id'])})"))


def _open(o):
    if o["status"] != "open":
        raise Error(tr("⛔ انتهى وقت الإضافة لهذا الطلب", "⛔ Adding to this order is closed"))


def _editable_bill(o, uid):
    _creator(o, uid)
    if o["status"] not in ("locked", "closed"):
        raise Error(tr("لا يمكن تعديل الفاتورة الآن", "The bill can't be edited right now"))


def _amount(v, allow_zero=True):
    a = parse_amount(str(v))
    if a is None or (not allow_zero and a == 0):
        raise Error(tr("❗ اكتب مبلغاً صحيحاً", "❗ Enter a valid amount"))
    return a


def user_json(uid):
    u = db.get_user(uid)
    return {"id": uid, "name": u["name"] if u else str(uid), "photo": avatar_url(uid), "lang": u["lang"] if u else "ar"}


# ---------- orders ----------

def order_summary(o, uid):
    r = db.get_restaurant(o["restaurant_id"])
    lines = db.get_lines(o["id"])
    eaters = {l["user_id"] for l in lines} | {p["user_id"] for p in db.order_partners(o["id"]) if p["status"] == "accepted"}
    return {"id": o["id"], "restaurant": rest_name(r), "restaurant_id": r["id"], "types": types_of(r),
            "platform": r["platform"], "platform_name": platform_name(r), "apps": apps(r), "shared": bool(r["shared"]), "status": o["status"],
            "creator": user_json(o["creator_id"]), "add_cutoff": o["add_cutoff"], "close_at": o["close_at"],
            "people": len(eaters),
            "ordered_at": o["ordered_at"], "eta_at": o["eta_at"], "arrived_at": o["arrived_at"],
            "joined": uid in eaters}


def active_orders(uid):
    rows = db.active_orders(chat()) + db.en_route_orders(chat(), db.now() - 6 * 3600)
    return [order_summary(o, uid) for o in rows]


def latest_order(uid):
    """The order the bar at the bottom of the app follows: one still running (the newest the person is in,
    else the newest), else today's last order until 12 hours after it started. None when there is none."""
    rows = db.active_orders(chat()) + db.en_route_orders(chat(), db.now() - 6 * 3600)
    if rows:
        summaries = [order_summary(o, uid) for o in rows]
        return max(summaries, key=lambda o: (o["joined"] or o["creator"]["id"] == uid, o["id"]))
    o = db.latest_order(chat(), db.now() - 12 * 3600)
    if not o:
        return None
    out = order_summary(o, uid)
    share = next((s["total"] for s in db.shares_of([o["id"]]) if s["user_id"] == uid), None)
    return {**out, "share": share}


def line_json(l, partners=(), names=None):
    """`partners`: rows of line_partners for this line. `parts` is what each eater pays for it.
    `names`: dish_names(), for English."""
    accepted = [p["user_id"] for p in partners if p["status"] == "accepted"]
    eaters = [l["user_id"]] + accepted
    item, variant = dish(l["item_name"], l["variant_name"], names)
    bowl = _bowl_json(l)
    if bowl:
        item = bowl.pop("name")
    return {"id": l["id"], "user": user_json(l["user_id"]), "item": item, "variant": variant,
            "price": l["unit_price"], "qty": l["qty"], "note": l["note"], "available": bool(l["available"]),
            "custom": bool(l["custom"]), "bowl": bowl,
            "with": [{"user": user_json(p["user_id"]), "status": p["status"]} for p in partners],
            "parts": {str(u): a for u, a in zip(eaters, ledger.split_equal(l["unit_price"] * l["qty"], len(eaters)))}}


def _bowl_json(l):
    """A built dish's line (see builder.py): its name and parts in the request's language, its parts as on the
    restaurant's menu ("kiosk", for ordering), and its picks (to edit or order it again). None for other lines."""
    if "options" not in l.keys() or not l["options"]:
        return None
    try:
        snap, en = json.loads(l["options"]), lang() == "en"
        return {"name": snap["name"][1 if en else 0], "text": builder.describe(snap, en),
                "kiosk_name": snap["name"][1], "kiosk": builder.describe(snap, True), "picks": snap["picks"], "total": snap["total"],
                "discount": snap["discount"], "builder": snap.get("builder") or _old_builder(l)}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        log.warning("line %s: unreadable bowl", l["id"])
        return None


def _old_builder(l):
    """The id of the builder a line saved before builders had ids belongs to (see builder.for_snapshot)."""
    cfg = builder.for_snapshot(db.get_restaurant(db.get_order(l["order_id"])["restaurant_id"]), {})
    return cfg["id"] if cfg else builder.DEFAULT_ID


def lines_json(oid):
    ps = {}
    for p in db.order_partners(oid):
        ps.setdefault(p["line_id"], []).append(p)
    names = dish_names()
    return [line_json(l, ps.get(l["id"], ()), names) for l in db.get_lines(oid)]


def menu_json(rid):
    """Items grouped by section, sections in the order they were first added (unsectioned last).
    In English a section is named by the first of its dishes that has an English section name."""
    items = db.list_items(rid)
    rank, sections = {}, {}
    for it, _ in sorted(items, key=lambda x: x[0]["id"]):
        rank.setdefault(it["section"], len(rank) if it["section"] else 10 ** 6)
        if lang() == "en" and it["section_en"]:
            sections.setdefault(it["section"], it["section_en"])
    items.sort(key=lambda x: rank[x[0]["section"]])
    photos = dish_photos()
    return [{"id": it["id"], "name": loc(it, "name"), "section": sections.get(it["section"], it["section"]),
             "photo": photos.get(it["id"]), "about": loc(it, "description"), "calories": it["calories"],
             "variants": [{"id": v["id"], "name": loc(v, "name"), "price": v["price"]} for v in vs]}
            for it, vs in items]


def order_detail(oid, uid):
    o = _order(oid)
    r = db.get_restaurant(o["restaurant_id"])
    d = order_summary(o, uid)
    d["kind"] = o["kind"]
    if o["kind"] == "split":
        d.update(meal_on=o["meal_on"], recorded_by=user_json(o["recorded_by"]),
                 mode="equal" if o["bill_total"] is not None else "each", can_edit=_split_can_edit(o, uid))
    d.update(delivery_fee=o["delivery_fee"], service_fee=o["service_fee"], bill_total=o["bill_total"],
             restaurant_id=r["id"], is_creator=o["creator_id"] == uid, link=r["link"],
             fav_items=[f["ref_id"] for f in db.favorites(uid) if f["kind"] == "i"],
             confirmed=sorted(db.confirmed_users(oid)),
             lines=lines_json(oid))
    if o["status"] in ("open", "locked"):
        d["offer"] = offers.best_by_restaurant().get(r["id"])
    cfgs = builder.builders(r)
    if cfgs:
        d.update(_builders_json(cfgs))
    if o["status"] == "open" or (o["status"] in ("locked", "closed") and o["creator_id"] == uid):
        d["menu"] = [] if cfgs else menu_json(r["id"])  # at the bill: for adding someone who ate with us
    if o["status"] == "finalized":
        left = order_unpaid(oid)
        d["shares"] = [{"user": user_json(s["user_id"]), "total": s["total"], "items": s["items"],
                        "delivery": s["delivery"], "service": s["service"], "unpaid": left.get(s["user_id"], 0)}
                       for s in db.get_shares(oid)]
        if uid != o["creator_id"]:  # sent but not confirmed yet by the organizer
            d["pending"] = db.pending_total(chat(), uid, o["creator_id"])
    elif o["status"] in ("locked", "closed"):
        d["split"] = [{"user": user_json(u), **s} for u, s in orders.split_for(oid).items()]
    d["receipt"] = receipt_url(oid)
    return d


async def create_order(uid, rid, cutoff, close, delivery, service):
    r = db.get_restaurant(rid)
    if not r or not r["active"]:
        raise Error(tr("اختر مطعماً", "Pick a restaurant"))
    cutoff, close = int(cutoff), int(close)
    if cutoff <= db.now():
        raise Error(tr("❗ آخر وقت للإضافة يجب أن يكون في المستقبل", "❗ The deadline to add must be in the future"))
    if close < cutoff:
        raise Error(tr(f"❗ وقت الإغلاق يجب أن يكون بعد {fmt_time(cutoff)}", f"❗ Closing time must be after {fmt_time(cutoff)}"))
    delivery, service = (0, 0) if r["shared"] else (_amount(delivery), _amount(service))
    soon = cutoff - db.now() <= config.CUTOFF_REMINDER_MINUTES * 60
    oid = db.create_order(chat(), rid, uid, cutoff, close, delivery, service, soon)
    await hub.order_opened(oid)
    await hub.notify(both(lambda: f"🍽 طلب جديد من {rest_name(r)}", lambda: f"🍽 New order from {rest_name(r)}"),
                     (f"{name(uid)} فتح طلباً، أضف طلبك قبل {fmt_time(cutoff)}",
                      f"{name(uid)} started an order. Add yours before {fmt_time(cutoff)}"),
                     order_url(oid), exclude=(uid,))
    await hub.announce(chat(), f"🍽 <b>بدأنا طلب جديد من {escape(r['name'])}!</b>\n"
                               f"{escape(name(uid))} فتح الطلب، آخر وقت للإضافة {fmt_time(cutoff)} ⏰", order_url(oid))
    return oid


async def add_line(uid, oid, variant_id=None, qty=1, note="", custom_name=None, custom_price=None, save=False,
                   partners=(), options=None):
    """`save` also adds a custom item to the restaurant's menu, unless one with that name exists.
    `partners`: teammates asked to share this dish (each one accepts or declines).
    `options`: a built dish's picks, at a build-your-own restaurant (the only thing it takes)."""
    o = _order(oid)
    _open(o)
    lid = _put_line(o, uid, variant_id, qty, note, custom_name, custom_price, save, options)
    db.unconfirm_user(oid, uid)
    for p in dict.fromkeys(p for p in partners or () if p != uid):
        await invite_partner(uid, lid, p, quiet=True)
    await hub.order_changed(oid)
    return lid


def _put_line(o, uid, variant_id=None, qty=1, note="", custom_name=None, custom_price=None, save=False,
              options=None):
    """A dish from the menu (variant_id) or one typed in (custom_name, custom_price) on uid's part of the order.
    At a build-your-own restaurant only a built dish (options: its picks), one per line."""
    qty = int(qty)
    if not 1 <= qty <= 50:
        raise Error(tr("❗ الكمية غير صحيحة", "❗ Invalid quantity"))
    note = (note or "").strip()[:200]
    r = db.get_restaurant(o["restaurant_id"])
    cfgs = builder.builders(r)
    if cfgs or options is not None:
        if not cfgs:
            raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
        if options is None:
            ar, en = ("» أو «".join(c["name"][0] for c in cfgs), "» or «".join(c["name"][1] for c in cfgs))
            raise Error(tr(f"❗ هذا المطعم طلبه «{ar}» بس", f"❗ This restaurant only takes «{en}»"))
        bid = options.get("builder") if isinstance(options, dict) else None
        cfg = builder.of(r, str(bid)) if bid is not None else cfgs[0]  # the first builder when the app names none
        if not cfg:
            raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
        snap = builder.snapshot(cfg, _picks(cfg, options))
        return db.add_line(o["id"], uid, cfg["name"][0], "", json.loads(snap)["pay"], 1, note, False, snap)
    if custom_name is not None:
        custom_name = custom_name.strip()[:60]
        if not custom_name:
            raise Error(tr("❗ اكتب اسم الصنف", "❗ Enter the dish name"))
        price = _amount(custom_price, allow_zero=False)
        lid = db.add_line(o["id"], uid, custom_name, "", price, qty, note, True)
        if save and not db.find_item(o["restaurant_id"], custom_name):
            db.upsert_item(o["restaurant_id"], custom_name, [("", price)])
    else:
        v = db.get_variant(int(variant_id or 0))
        it = v and db.get_item(v["item_id"])
        if not it or it["restaurant_id"] != o["restaurant_id"]:
            raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
        lid = db.add_line(o["id"], uid, it["name"], v["name"], v["price"], qty, note, False)
    return lid


def _picks(cfg, options):
    try:
        return builder.clean(cfg, options)
    except builder.Invalid as e:
        raise Error(str(e))


async def update_bowl(uid, lid, options):
    """Change my built dish while the order is open: new picks, new price, with the builder it was made with."""
    l, o = _my_open_line(uid, lid)
    try:
        cfg = builder.for_snapshot(db.get_restaurant(o["restaurant_id"]), json.loads(l["options"]))
    except (ValueError, AttributeError):
        cfg = None
    if not cfg:
        raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
    snap = builder.snapshot(cfg, _picks(cfg, options))
    db.set_line_bowl(l["id"], json.loads(snap)["pay"], snap)
    db.unconfirm_user(o["id"], uid)
    await hub.order_changed(o["id"])


def past_bowls(uid, rid, bid=None):
    """uid's past built dishes from one of a restaurant's builders (the first when bid is None), each once (newest
    first, up to 20), priced as the menu is now."""
    r = _restaurant(rid)
    cfg = builder.of(r, bid)
    if not cfg:
        return []
    seen = {}
    for row in db.user_bowls(uid, r["id"]):
        try:
            snap = json.loads(row["options"])
            if builder.for_snapshot(r, snap) is not cfg:
                continue
            picks = builder.clean(cfg, snap["picks"])
        except (ValueError, KeyError, TypeError, AttributeError, builder.Invalid):
            continue  # a dish the menu can't make any more
        k = builder.key_of(picks)
        if k in seen:
            seen[k]["n"] += 1
        elif len(seen) < 20:
            snap = json.loads(builder.snapshot(cfg, picks))
            seen[k] = {"picks": picks, "pay": snap["pay"], "total": snap["total"], "at": row["created_at"], "n": 1,
                       "text": builder.describe(snap, lang() == "en")}
    return list(seen.values())


# ---------- sharing a dish ----------

def _dish_label(l):
    item, variant = dish(l["item_name"], l["variant_name"], dish_names())
    return item + (f" ({variant})" if variant else "")


def _line_label(l):
    return (f"{l['qty']}× " if l["qty"] > 1 else "") + _dish_label(l)


def _my_open_line(uid, lid):
    l = db.get_line(int(lid))
    if not l or l["user_id"] != uid:
        raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
    o = _order(l["order_id"])
    _open(o)
    return l, o


async def invite_partner(uid, lid, partner, quiet=False):
    """Ask a teammate to share my dish; they get a notification to accept or decline."""
    l, o = _my_open_line(uid, lid)
    if orders.is_shared(o):
        raise Error(tr("الفاتورة المشتركة تتقسم على الكل أصلاً", "A shared bill is already split between everyone"))
    partner = int(partner)
    if partner == uid or not db.get_user(partner):
        raise Error(tr("اختر شخص من الفريق", "Pick someone from the team"))
    if any(p["user_id"] == partner for p in db.line_partners(l["id"])):
        raise Error(tr(f"{name(partner)} موجود مسبقاً", f"{name(partner)} is already in"))
    db.add_partner(l["id"], partner)
    # what they pay if they say yes: split with the owner, them, and whoever already said yes
    each = l["unit_price"] * l["qty"] // (1 + sum(p["status"] == "accepted" for p in db.line_partners(l["id"])))
    r = db.get_restaurant(o["restaurant_id"])
    await hub.notify((f"🍽 {name(uid)} يبي يتقاسم معك", f"🍽 {name(uid)} wants to share a dish with you"),
                     both(lambda: f"{_line_label(l)} من {rest_name(r)} — نصيبك تقريباً {app_money(each)}. "
                                  "وافق أو اعتذر من التطبيق",
                          lambda: f"{_line_label(l)} from {rest_name(r)} — your share is about {app_money(each)}. "
                                  "Accept or decline in the app"), order_url(o["id"]), users=[partner])
    if not quiet:
        await hub.order_changed(o["id"])


async def answer_partner(uid, lid, accept):
    """The invited teammate says yes (the price is split with them) or no."""
    l = db.get_line(int(lid))
    p = l and next((p for p in db.line_partners(l["id"]) if p["user_id"] == uid), None)
    if not p:
        raise Error(tr("الدعوة غير موجودة", "Invite not found"))
    o = _order(l["order_id"])
    _open(o)
    if p["status"] == "accepted" and accept:
        return
    if accept:
        db.accept_partner(l["id"], uid)
        if not db.user_lines(o["id"], uid):  # nothing else to confirm: saying yes is their confirmation
            db.confirm_user(o["id"], uid)
        await hub.notify((f"✅ {name(uid)} بيتقاسم معك", f"✅ {name(uid)} is sharing with you"),
                         both(lambda: f"{_line_label(l)} — السعر يتقسم بينكم",
                              lambda: f"{_line_label(l)} — the price is split between you"),
                         order_url(o["id"]), users=[l["user_id"]])
    else:
        db.remove_partner(l["id"], uid)
        await hub.notify((f"🙅 {name(uid)} اعتذر", f"🙅 {name(uid)} declined"),
                         both(lambda: f"ما بيتقاسم معك {_line_label(l)}", lambda: f"Won't share {_line_label(l)} with you"),
                         order_url(o["id"]), users=[l["user_id"]])
    await hub.order_changed(o["id"])


async def remove_partner(uid, lid, partner):
    """The owner takes someone off their dish, or a partner steps out of it."""
    l = db.get_line(int(lid))
    partner = int(partner)
    if not l or not any(p["user_id"] == partner for p in db.line_partners(l["id"])):
        raise Error(tr("غير موجود", "Not found"))
    o = _order(l["order_id"])
    if not (o["creator_id"] == uid and o["status"] in ("locked", "closed")):  # the organizer, fixing the bill
        if uid not in (l["user_id"], partner):
            raise Error(tr("غير موجود", "Not found"))
        _open(o)
    db.remove_partner(l["id"], partner)
    if not db.user_lines(o["id"], partner) and not any(p["user_id"] == partner and p["status"] == "accepted"
                                                       for p in db.order_partners(o["id"])):
        db.unconfirm_user(o["id"], partner)
    owner = uid != partner  # taken off by the dish's owner or the organizer, rather than stepping out
    other = partner if owner else l["user_id"]
    await hub.notify((f"✂️ {name(uid)} {'شالك من' if owner else 'طلع من'} المشاركة",
                      f"✂️ {name(uid)} {'removed you from' if owner else 'left'} a shared dish"),
                     both(lambda: _line_label(l), lambda: _line_label(l)), order_url(o["id"]), users=[other])
    await hub.order_changed(o["id"])


async def shared_pick(uid, oid, item_id):
    """Headcount order: pick one item (or None = not eating)."""
    o = _order(oid)
    _open(o)
    it = db.get_item(int(item_id)) if item_id else None
    if item_id and (not it or it["restaurant_id"] != o["restaurant_id"]):
        raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
    db.delete_user_lines(oid, uid)
    db.unconfirm_user(oid, uid)
    if it:
        db.add_line(oid, uid, it["name"], "", 0, 1, "", False)
    await hub.order_changed(oid)


async def change_line(uid, lid, qty=None, note=None):
    l = db.get_line(lid)
    if not l or l["user_id"] != uid:
        raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
    _open(_order(l["order_id"]))
    db.unconfirm_user(l["order_id"], uid)
    if note is not None:
        db.set_line_note(lid, str(note).strip()[:200])
        if qty is None:
            return await hub.order_changed(l["order_id"])
    qty = int(qty)
    if qty <= 0:
        db.delete_line(lid)
    elif l["options"] and qty > 1:
        raise Error(tr("❗ كل طبق لحاله: أضف واحد ثاني", "❗ One dish per line: add another one"))
    else:
        db.set_line_qty(lid, min(qty, 50))
    await hub.order_changed(l["order_id"])


async def leave(uid, oid):
    _open(_order(oid))
    db.delete_user_lines(oid, uid)
    db.leave_shared_lines(oid, uid)
    db.unconfirm_user(oid, uid)
    await hub.order_changed(oid)


async def confirm(uid, oid):
    """"Yes, that is my order": only confirmed people are counted when adding closes."""
    o = _order(oid)
    _open(o)
    if uid not in participants(oid):
        raise Error(tr("سلتك فاضية، اختر صنف أولاً", "Your cart is empty, pick a dish first"))
    db.confirm_user(oid, uid)
    await hub.order_changed(oid)


def unconfirmed(oid):
    return [u for u in participants(oid) if u not in db.confirmed_users(oid)]


async def drop_unconfirmed(oid):
    """Adding closed: lines nobody confirmed are not part of the order."""
    r = db.get_restaurant(_order(oid)["restaurant_id"])
    for p in db.drop_pending_partners(oid):
        await hub.notify(("⌛ دعوة المشاركة انتهت", "⌛ Share invite expired"),
                         (f"{name(p['user_id'])} ما رد، والصنف كامل عليك", f"{name(p['user_id'])} didn't reply, so the dish is all yours"),
                         order_url(oid), users=[p["owner"]])
    for u in unconfirmed(oid):
        db.delete_user_lines(oid, u)
        await hub.notify(both(lambda: f"❌ طلبك من {rest_name(r)} ما انحسب", lambda: f"❌ Your {rest_name(r)} order didn't count"),
                         ("ما أكدت طلبك قبل ما تقفل الإضافة", "You didn't confirm it before adding closed"), order_url(oid),
                         users=[u])


async def close_order(uid, oid):
    o = _order(oid)
    _creator(o, uid)
    if o["status"] not in ("open", "locked"):
        raise Error(tr("الطلب مغلق مسبقاً", "The order is already closed"))
    if o["status"] == "open":
        await drop_unconfirmed(oid)
    db.set_status(oid, "closed")
    await hub.order_changed(oid)
    await hub.notify((f"🔒 أُغلق طلب #{oid}", f"🔒 Order #{oid} closed"), ("المنظم يراجع الفاتورة", "The organizer is reviewing the bill"),
                     order_url(oid), users=participants(oid),
                     exclude=(uid,),
                     group_html=f"🔒 أُغلق طلب #{oid}. {mention(uid)} راجع الفاتورة 🧾 ثم اعتمدها ✅", oid=oid)


async def extend_order(uid, oid, minutes):
    """The organizer gives everyone more time to add. A locked order (not yet ordered from the restaurant)
    opens again. Everyone is told the new time, and people who have not confirmed get their own nudge."""
    o = _order(oid)
    _creator(o, uid)
    if o["status"] not in ("open", "locked"):
        raise Error(tr("⛔ الطلب انقفل، ما ينفع تمدد الوقت", "⛔ The order is closed, you can't add time"))
    if o["ordered_at"]:
        raise Error(tr("⛔ طلبت من المطعم خلاص، ما ينفع تمدد الوقت", "⛔ Already ordered from the restaurant, you can't add time"))
    minutes = int(minutes)
    if not 1 <= minutes <= 180:
        raise Error(tr("❗ اختر مدة بين دقيقة و180 دقيقة", "❗ Pick between 1 and 180 minutes"))
    t = db.now()
    cutoff = max(o["add_cutoff"], t) + minutes * 60
    close = max(o["close_at"] + cutoff - o["add_cutoff"], cutoff)
    db.extend_order(oid, cutoff, close, cutoff - t <= config.CUTOFF_REMINDER_MINUTES * 60)
    await hub.order_changed(oid)
    r = db.get_restaurant(o["restaurant_id"])
    reopened = o["status"] == "locked"
    await hub.notify(both(lambda: f"⏰ {'رجعت الإضافة' if reopened else 'تمدد وقت'} طلب {rest_name(r)}",
                          lambda: f"⏰ {rest_name(r)} order {'is open again' if reopened else 'got more time'}"),
                     (f"{name(uid)} مدد الوقت {minutes} دقيقة، آخر وقت للإضافة صار {fmt_time(cutoff)}",
                      f"{name(uid)} added {minutes} min. New deadline to add: {fmt_time(cutoff)}"),
                     order_url(oid), exclude=(uid,),
                     group_html=f"⏰ {mention(uid)} مدد وقت طلب #{oid} من <b>{escape(r['name'])}</b> "
                                f"{minutes} دقيقة، آخر وقت للإضافة صار {fmt_time(cutoff)}", oid=oid)
    waiting = [u for u in unconfirmed(oid) if u != uid]
    if waiting:
        await hub.notify(both(lambda: f"⚠️ لسه ما أكدت طلبك من {rest_name(r)}",
                              lambda: f"⚠️ You haven't confirmed your {rest_name(r)} order"),
                         (f"عندك لين {fmt_time(cutoff)} — أكّده وإلا ما ينحسب",
                          f"You have until {fmt_time(cutoff)} — confirm it or it won't count"),
                         order_url(oid), users=waiting)
    return {"add_cutoff": cutoff, "close_at": close}


_nudged = {}


async def nudge_unconfirmed(uid, oid):
    """The organizer reminds everyone who has not confirmed yet (once a minute at most)."""
    o = _order(oid)
    _creator(o, uid)
    _open(o)
    waiting = [u for u in unconfirmed(oid) if u != uid]
    if not waiting:
        raise Error(tr("الكل أكد طلبه 👌", "Everyone has confirmed 👌"))
    if db.now() - _nudged.get(oid, 0) < 60:
        raise Error(tr("⏳ ذكّرتهم قبل شوي، انتظر دقيقة", "⏳ You just reminded them, wait a minute"))
    _nudged[oid] = db.now()
    r = db.get_restaurant(o["restaurant_id"])
    await hub.notify(both(lambda: f"⚠️ أكّد طلبك من {rest_name(r)}", lambda: f"⚠️ Confirm your {rest_name(r)} order"),
                     (f"{name(uid)} يذكّرك: أكّد قبل {fmt_time(o['add_cutoff'])} وإلا ما ينحسب",
                      f"{name(uid)} reminds you: confirm before {fmt_time(o['add_cutoff'])} or it won't count"),
                     order_url(oid), users=waiting)
    return {"sent": len(waiting)}


def _not_split(o):
    """A split (a bill already paid outside the app) is never ordered, delivered or cancelled like an app order."""
    if o["kind"] == "split":
        raise Error(tr("❗ هذي قطة، مو طلب من المطعم", "❗ This is a split, not an order from the restaurant"))


async def mark_ordered(uid, oid, minutes):
    """The organizer ordered from the restaurant: tell everyone in the order when to expect the food.
    Calling it again just moves the arrival time."""
    o = _order(oid)
    _not_split(o)
    _creator(o, uid)
    if o["status"] == "open":
        raise Error(tr("⛔ أغلق الإضافة أولاً، بعدها اطلب من المطعم", "⛔ Close adding first, then order from the restaurant"))
    if o["status"] == "cancelled":
        raise Error(tr("الطلب ملغي", "The order is cancelled"))
    minutes = int(minutes)
    if not 5 <= minutes <= 180:
        raise Error(tr("❗ اختر وقت وصول بين 5 و180 دقيقة", "❗ Pick an arrival time between 5 and 180 minutes"))
    r = db.get_restaurant(o["restaurant_id"])
    first = not o["ordered_at"] or o["arrived_at"]
    eta = db.now() + minutes * 60
    db.set_delivery(oid, o["ordered_at"] if not first else db.now(), eta)
    await hub.notify(both(lambda: f"🛵 طلب {rest_name(r)} في الطريق" if first else f"⏱ تغيّر وقت وصول {rest_name(r)}",
                          lambda: f"🛵 Your {rest_name(r)} order is on the way" if first
                          else f"⏱ New arrival time for {rest_name(r)}"),
                     (f"يوصل تقريباً الساعة {fmt_time(eta)} (بعد {minutes} دقيقة)",
                      f"Arriving around {fmt_time(eta)} (in {minutes} min)"), order_url(oid),
                     users=participants(oid), exclude=(uid,),
                     group_html=f"🛵 طلب #{oid} من <b>{escape(r['name'])}</b> في الطريق، يوصل تقريباً {fmt_time(eta)}",
                     oid=oid)


async def mark_arrived(uid, oid):
    o = _order(oid)
    _not_split(o)
    _creator(o, uid)
    if o["status"] == "open":
        raise Error(tr("⛔ أغلق الإضافة أولاً", "⛔ Close adding first"))
    if o["status"] == "cancelled":
        raise Error(tr("الطلب ملغي", "The order is cancelled"))
    if o["arrived_at"]:
        raise Error(tr("مسجّل إنه وصل", "Already marked as arrived"))
    if not o["ordered_at"]:  # it came without anyone setting an arrival time
        db.set_delivery(oid, db.now(), db.now())
    db.set_arrived(oid)
    r = db.get_restaurant(o["restaurant_id"])
    await hub.notify(both(lambda: f"🍽 وصل الأكل من {rest_name(r)}!", lambda: f"🍽 Your food from {rest_name(r)} is here!"),
                     ("تعال استلم طلبك 😋", "Come grab your order 😋"), order_url(oid),
                     users=participants(oid), exclude=(uid,),
                     group_html=f"🍽 وصل أكل طلب #{oid} من <b>{escape(r['name'])}</b>! تعالوا استلموا 😋", oid=oid,
                     sound="alarm")


async def cancel_order(uid, oid):
    o = _order(oid)
    _not_split(o)
    _creator(o, uid)
    if o["status"] in ("finalized", "cancelled"):
        raise Error(tr("لا يمكن إلغاء هذا الطلب", "This order can't be cancelled"))
    db.set_status(oid, "cancelled")
    await hub.order_changed(oid)
    await hub.notify((f"❌ أُلغي طلب #{oid}", f"❌ Order #{oid} cancelled"), ("لن يُحسب على أحد شيء", "Nobody will be charged"),
                     order_url(oid), users=participants(oid),
                     exclude=(uid,), group_html=f"❌ تم إلغاء طلب #{oid}. لن يُحسب على أحد شيء.", oid=oid)


def participants(oid):
    """Everyone eating: people with lines and people sharing a dish."""
    return ({l["user_id"] for l in db.get_lines(oid)}
            | {p["user_id"] for p in db.order_partners(oid) if p["status"] == "accepted"})


async def bill_line(uid, lid, price=None, toggle=False, note=None):
    """The organizer fixes someone's line: unit price (extra cheese costs more), note, or not available.
    Prices and notes can be fixed any time before the bill is approved."""
    l = db.get_line(lid)
    if not l:
        raise Error(tr("الصنف غير موجود", "Dish not found"))
    o = _order(l["order_id"])
    if toggle:
        _editable_bill(o, uid)
        db.toggle_line(lid)
    else:
        _creator(o, uid)
        if o["status"] not in ("open", "locked", "closed"):
            raise Error(tr("لا يمكن تعديل الفاتورة الآن", "The bill can't be edited right now"))
    if note is not None:
        db.set_line_note(lid, str(note).strip()[:200])
    if price is not None:
        new = _amount(price)
        if new != l["unit_price"]:
            db.set_line_price(lid, new)
            change = both(lambda: f"{_dish_label(l)}: {app_money(l['unit_price'])} ← {app_money(new)}",
                          lambda: f"{_dish_label(l)}: {app_money(l['unit_price'])} → {app_money(new)}")
            if l["user_id"] != uid:
                await hub.notify((f"✏️ {name(uid)} عدّل سعر طلبك", f"✏️ {name(uid)} changed your price"), change,
                                 order_url(o["id"]), users=[l["user_id"]])
            sharing = [p["user_id"] for p in db.line_partners(lid) if p["status"] == "accepted" and p["user_id"] != uid]
            if sharing:
                await hub.notify((f"✏️ {name(uid)} عدّل سعر صنف تتقاسمه", f"✏️ {name(uid)} changed the price of a dish you share"),
                                 change, order_url(o["id"]), users=sharing)
    await hub.order_changed(l["order_id"])


async def add_eater(uid, oid, eater, variant_id=None, item_id=None, custom_name=None, custom_price=None, qty=1,
                    share_line=None, options=None):
    """While the bill is reviewed, the organizer counts in someone who ate with us but wasn't in the order:
    with a dish of their own, or sharing a dish already on the bill (its price is split with them).
    In a headcount order they are simply counted. Delivery and service are then split with them too."""
    o = _order(oid)
    _editable_bill(o, uid)
    eater = int(eater or 0)
    if not db.get_user(eater):
        raise Error(tr("اختر شخص من الفريق", "Pick someone from the team"))
    if orders.is_shared(o):
        if any(l["user_id"] == eater and l["available"] for l in db.get_lines(oid)):
            raise Error(tr(f"{name(eater)} محسوب معنا أصلاً", f"{name(eater)} is already counted"))
        it = db.get_item(int(item_id or 0))
        if not it or it["restaurant_id"] != o["restaurant_id"]:
            raise Error(tr("اختر الصنف اللي أكله", "Pick what they ate"))
        l = db.get_line(db.add_line(oid, eater, it["name"], "", 0, 1, "", False))
        what = both(lambda: _dish_label(l), lambda: _dish_label(l))
    elif share_line:
        l = db.get_line(int(share_line))
        if not l or l["order_id"] != oid or not l["available"]:
            raise Error(tr("هذا الصنف لم يعد موجوداً", "This dish is no longer available"))
        if eater == l["user_id"] or any(p["user_id"] == eater for p in db.line_partners(l["id"])):
            raise Error(tr(f"{name(eater)} موجود مسبقاً", f"{name(eater)} is already in"))
        db.add_partner(l["id"], eater)
        db.accept_partner(l["id"], eater)
        what = both(lambda: f"تتقاسم {_line_label(l)} مع {name(l['user_id'])}",
                    lambda: f"Sharing {_line_label(l)} with {name(l['user_id'])}")
    else:
        l = db.get_line(_put_line(o, eater, variant_id, qty, "", custom_name, custom_price, options=options))
        what = both(lambda: _line_label(l), lambda: _line_label(l))
    db.confirm_user(oid, eater)
    if eater != uid:
        r = db.get_restaurant(o["restaurant_id"])
        await hub.notify(both(lambda: f"🧾 {name(uid)} حسبك على طلب {rest_name(r)}",
                              lambda: f"🧾 {name(uid)} added you to the {rest_name(r)} order"),
                         (f"{what[0]} — نصيبك يوصلك لما تتعتمد الفاتورة", f"{what[1]} — you'll see your share once the bill is approved"),
                         order_url(oid), users=[eater])
    await hub.order_changed(oid)


async def bill_fees(uid, oid, delivery=None, service=None, total=None):
    o = _order(oid)
    _editable_bill(o, uid)
    if delivery is not None:
        db.set_fee(oid, "delivery_fee", _amount(delivery))
    if service is not None:
        db.set_fee(oid, "service_fee", _amount(service))
    if total is not None:
        db.set_bill_total(oid, _amount(total, allow_zero=False))
    await hub.order_changed(oid)


# ---------- the bill's photo ----------
# The organizer photographs the delivery app's bill: its dishes are read and matched to what each person
# ordered, so the prices, fees and total in the app become the ones actually paid. Not for split-bill
# restaurants, where people only pick a dish and the total is divided equally.

RECEIPTS = Path(__file__).resolve().parent.parent / "receipts"  # behind the login, like profile photos


def receipt_file(oid):
    f = RECEIPTS / f"{int(oid)}.jpg"
    return f if f.is_file() else None


def receipt_url(oid):
    f = receipt_file(oid)
    return f"/api/orders/{int(oid)}/receipt.jpg?v={int(f.stat().st_mtime)}" if f else ""


def _bill_order(oid, uid):
    o = _order(oid)
    _editable_bill(o, uid)
    if orders.is_shared(o):
        raise Error(tr("هذا المطعم فاتورته مشتركة: اكتب الإجمالي بس", "This restaurant splits the bill: just enter the total"))
    return o


def _dish_groups(oid):
    """The order's dishes still on the bill, one group per dish and size: who ordered it, how many, at what price."""
    items_en, sizes_en = db.english_names()
    en_item = {r["name"]: r["name_en"] for r in items_en if r["name_en"]}
    en_size = {(v["item"], v["name"]): v["name_en"] for v in sizes_en if v["name_en"]}
    groups = {}
    for l in db.get_lines(oid):
        if not l["available"] or l["options"]:  # a built dish has no name on the bill to match
            continue
        key = f"{l['item_name']}|{l['variant_name'] or ''}"
        g = groups.setdefault(key, {"key": key, "item": l["item_name"], "variant": l["variant_name"] or "", "qty": 0, "lines": []})
        g["qty"] += l["qty"]
        g["lines"].append(l)
    for g in groups.values():
        item, size = g["item"], g["variant"]
        names = [item, f"{item} {size}".strip()]
        if en_item.get(item):
            names += [en_item[item], f"{en_item[item]} {en_size.get((item, size), '')}".strip()]
        g["names"] = names
        prices = [l["unit_price"] for l in g["lines"]]
        g["unit"] = max(set(prices), key=prices.count)
    return list(groups.values())


async def read_receipt(uid, oid, image):
    """Read the bill's photo and suggest each dish's price from it, and the fees. Nothing changes until applied."""
    o = _bill_order(oid, uid)
    data = _image_bytes(image, JPEG)
    try:
        boxes = [b for b in await ocr.read_image(data) if not b.get("p")]
    except ocr.OcrError as e:
        raise Error(str(e))
    bill = receipt.parse(boxes)
    if not bill["items"] and bill["total"] is None:
        raise Error(tr("😕 ما قدرت أقرأ الفاتورة، جرّب صورة أوضح للفاتورة كاملة",
                       "😕 Couldn't read the bill, try a clearer photo of the whole bill"))
    _put(RECEIPTS / f"{int(oid)}.jpg", data)
    groups = _dish_groups(oid)
    pairs, qty_of, sure = receipt.match(bill, groups)
    names = dish_names()
    out_groups = []
    for g in groups:
        found = pairs.get(g["key"], [])
        qty = sum(qty_of[i] for i in found)
        paid = sum(bill["items"][i]["price"] for i in found)
        item, variant = dish(g["item"], g["variant"], names)
        out_groups.append({"key": g["key"], "item": item, "variant": variant, "qty": g["qty"], "unit": g["unit"],
                           "match": found, "sure": bool(found) and all(sure[i] for i in found),
                           # what one costs on the bill (all of the bill's rows for it, over how many there were)
                           "suggest": round(paid / qty) if found and qty else None, "bill_qty": qty if found else None,
                           "lines": [{"id": l["id"], "user": user_json(l["user_id"]), "qty": l["qty"], "price": l["unit_price"]}
                                     for l in g["lines"]]})
    return {"items": [{"i": i, "name": it["name"], "details": it["details"], "qty": qty_of.get(i) or it["qty"],
                       "read_qty": it["qty"], "price": it["price"]} for i, it in enumerate(bill["items"])],
            "groups": out_groups, "delivery": bill["delivery"], "service": bill["service"], "discount": bill["discount"],
            "subtotal": bill["subtotal"], "total": bill["total"],
            "now": {"delivery": o["delivery_fee"], "service": o["service_fee"]}, "receipt": receipt_url(oid)}


async def apply_receipt(uid, oid, prices, delivery, service):
    """Use the checked prices and fees: prices = {line id: unit price}. Each person whose share changed hears
    once, with their new share."""
    o = _bill_order(oid, uid)
    lines = {l["id"]: l for l in db.get_lines(oid)}
    new = {}
    for lid, price in (prices or {}).items():
        lid = int(lid)
        if lid not in lines:
            raise Error(tr("الصنف غير موجود", "Dish not found"))
        new[lid] = _amount(price)
    fees = (_amount(delivery) if delivery is not None else o["delivery_fee"],
            _amount(service) if service is not None else o["service_fee"])
    before = orders.split_for(oid)
    for lid, price in new.items():
        if price != lines[lid]["unit_price"]:
            db.set_line_price(lid, price)
    db.set_fee(oid, "delivery_fee", fees[0])
    db.set_fee(oid, "service_fee", fees[1])
    after = orders.split_for(oid)
    await hub.order_changed(oid)
    r = db.get_restaurant(o["restaurant_id"])
    for u, s in after.items():
        old = before.get(u, {}).get("total")
        if u != uid and old != s["total"]:
            await hub.notify((f"🧾 {name(uid)} طابق الأسعار مع فاتورة {rest_name(r)}", f"🧾 {name(uid)} matched the prices to the {rest_name(r)} bill"),
                             (f"نصيبك صار {app_money(s['total'])}" + (f" (كان {app_money(old)})" if old is not None else ""),
                              f"Your share is now {app_money(s['total'])}" + (f" (was {app_money(old)})" if old is not None else "")),
                             order_url(oid), users=[u])
    return {"total": sum(s["total"] for s in after.values())}


async def finalize(uid, oid):
    o = _order(oid)
    _editable_bill(o, uid)
    if orders.is_shared(o) and not o["bill_total"]:
        raise Error(tr("أدخل إجمالي الفاتورة أولاً", "Enter the bill total first"))
    shares = orders.split_for(oid)
    if not shares:
        raise Error(tr("لا توجد أصناف متوفرة. ألغِ الطلب بدلاً من ذلك.", "No dishes are available. Cancel the order instead."))
    db.finalize_order(oid, shares)
    await hub.order_changed(oid)
    await hub._group(orders.announce_final, oid)
    r = db.get_restaurant(o["restaurant_id"])
    for s in db.get_shares(oid):
        if s["user_id"] != uid:
            await hub.notify(both(lambda: f"✅ فاتورة {rest_name(r)}", lambda: f"✅ {rest_name(r)} bill"),
                             both(lambda: f"نصيبك {app_money(s['total'])} — حوّله إلى {name(uid)}",
                                  lambda: f"Your share is {app_money(s['total'])} — send it to {name(uid)}"),
                             order_url(oid), users=[s["user_id"]])


# ---------- splits: a bill paid outside the app ----------
# Saved as an order born approved, owed to whoever paid (its creator), so balances, history, reminders and the
# monthly summary treat it like any app order. Only shares are stored, no dishes.

SPLIT_MAX_PEOPLE = 50
SPLIT_DAYS_BACK = 365  # how old a bill can be when it's recorded


def _split_user(v, error):
    try:
        u = int(v)
    except (TypeError, ValueError):
        u = None
    if not u or not db.get_user(u):
        raise Error(error)
    return u


def _split_place(rid, typed):
    """-> (a restaurant's id, None) or (None, the typed name). Nothing is created here. Any restaurant's id is
    fine, hidden ones too: an edit sends back the one the split already names."""
    if rid:
        r = db.get_restaurant(int(rid)) if str(rid).isdigit() else None
        if r:
            return r["id"], None
    typed = " ".join(str(typed or "").split())
    if not typed:
        raise Error(tr("❗ اختر مطعماً أو اكتب اسمه", "❗ Pick a restaurant or type its name"))
    if len(typed) > 60:
        raise Error(tr("❗ اسم المطعم طويل", "❗ The restaurant's name is too long"))
    return None, typed


def _meal_day(text):
    try:
        day = datetime.strptime(str(text or ""), "%Y-%m-%d").date()
    except ValueError:
        day = None
    today = datetime.now(config.TZ).date()
    if not day or day > today or (today - day).days > SPLIT_DAYS_BACK:
        raise Error(tr("❗ اختر تاريخاً صحيحاً، مو في المستقبل", "❗ Pick a valid date, not in the future"))
    return day.isoformat()


def _split_people(d, payer):
    """-> (mode, [(user, amount)]). In "equal" mode the amounts are None: the total is split."""
    mode = "equal" if d.get("mode") == "equal" else "each"
    people, seen = [], set()
    for p in d.get("people") or []:
        u = _split_user(p.get("user_id") if isinstance(p, dict) else None, tr("❗ شخص غير معروف", "❗ Unknown person"))
        if u in seen:
            raise Error(tr(f"❗ {name(u)} مكرر", f"❗ {name(u)} is listed twice"))
        seen.add(u)
        amount = None
        if mode == "each":
            amount = parse_amount(str(p.get("amount") or ""))
            if not amount:
                raise Error(tr(f"❗ اكتب مبلغ {name(u)}", f"❗ Enter {name(u)}'s amount"))
        people.append((u, amount))
    if len(people) > SPLIT_MAX_PEOPLE:
        raise Error(tr(f"❗ أكثر شي {SPLIT_MAX_PEOPLE} شخص", f"❗ At most {SPLIT_MAX_PEOPLE} people"))
    if not any(u != payer for u, _ in people):
        raise Error(tr("❗ أضف شخصاً غير اللي دفع", "❗ Add someone other than who paid"))
    return mode, people


def _split_shares(mode, people, total, delivery, service):
    """Fees are split equally, as in app orders."""
    if mode == "equal":
        return ledger.split_shared([u for u, _ in people], total, delivery, service)
    return ledger.split_order([(u, amount, 1, 1) for u, amount in people], delivery, service)


def _split(oid):
    o = _order(oid)
    if o["kind"] != "split" or o["status"] != "finalized":
        raise Error(tr("❗ هذي مو قطة، أو انحذفت", "❗ This isn't a split, or it was deleted"))
    return o


def _split_editable(o, uid):
    """Who recorded it or who paid, until someone in it pays the payer: after that, a change would rewrite
    what a transfer was for."""
    if uid not in (o["creator_id"], o["recorded_by"]):
        raise Error(tr("❗ بس اللي سجّلها أو اللي دفع يقدر يعدّلها", "❗ Only who recorded it or who paid can change it"))
    payer = o["creator_id"]
    people = [s["user_id"] for s in db.get_shares(o["id"]) if s["user_id"] != payer]
    if db.payments_since(chat(), payer, people, o["finalized_at"]):
        raise Error(tr(f"❗ فيه أحد حوّل لـ{name(payer)} بعد القطة، ما تقدر تعدّلها",
                       f"❗ Someone has paid {name(payer)} since, so it can't be changed"))


def _split_can_edit(o, uid):
    if o["status"] != "finalized":
        return False
    try:
        _split_editable(o, uid)
        return True
    except Error:
        return False


def _split_role(u, shares, payer):
    """What a split means for u: ("owe", amount, to whom), ("owed", what the others owe), or None.
    Who is owed is part of it: a new payer with the same amounts still moves everyone's debt."""
    if u == payer:
        return "owed", sum(t for p, t in shares.items() if p != payer)
    return ("owe", shares[u], payer) if u in shares else None


async def _split_changed(oid, uid, r, old, old_payer, new, payer):
    """Tell each person (but the one editing) whose part of it changed. old/new: {user: share total}."""
    title = both(lambda: f"✏️ {name(uid)} عدّل قطة {rest_name(r)}", lambda: f"✏️ {name(uid)} changed the {rest_name(r)} bill")
    for u in sorted(set(old) | set(new) | {old_payer, payer}):
        before, after = _split_role(u, old, old_payer), _split_role(u, new, payer)
        if u == uid or before == after:
            continue
        if after and after[0] == "owe":
            body = both(lambda: f"نصيبك الحين {app_money(after[1])} — حوّله إلى {name(payer)}",
                        lambda: f"Your share is now {app_money(after[1])} — send it to {name(payer)}")
        elif after:
            body = both(lambda: f"لك {app_money(after[1])} عند الشباب", lambda: f"The others owe you {app_money(after[1])}")
        elif before[0] == "owe":
            body = ("شالك منها، ما عليك شيء", "You were taken off it — you owe nothing")
        else:
            body = ("ما عاد لك منها شيء", "Nobody owes you for it now")
        await hub.notify(title, body, order_url(oid), users=[u])


async def delete_split(uid, oid):
    o = _split(oid)
    _split_editable(o, uid)
    db.set_status(o["id"], "deleted")
    r, payer = db.get_restaurant(o["restaurant_id"]), o["creator_id"]
    people = {s["user_id"] for s in db.get_shares(o["id"])} | {payer}
    for u in sorted(people - {uid}):
        await hub.notify(both(lambda: f"🗑 {name(uid)} حذف قطة {rest_name(r)}", lambda: f"🗑 {name(uid)} deleted the {rest_name(r)} bill"),
                         ("ما عاد لك منها شيء", "Nobody owes you for it now") if u == payer
                         else ("ما عليك منها شيء", "You owe nothing for it"), order_url(o["id"]), users=[u])


async def save_split(uid, d, oid=None):
    """Record a bill paid outside the app (oid None), or change one: each person's share lands on their balance,
    owed to whoever paid."""
    old = None
    if oid is not None:
        old = _split(oid)
        _split_editable(old, uid)
    payer = _split_user(d.get("payer_id"), tr("❗ اختر مين دفع", "❗ Pick who paid"))
    rid, typed = _split_place(d.get("restaurant_id"), d.get("restaurant_name"))
    meal_on = _meal_day(d.get("date"))
    mode, people = _split_people(d, payer)
    total = None
    if mode == "equal":
        total = parse_amount(str(d.get("total") or ""))
        if not total:
            raise Error(tr("❗ اكتب الإجمالي", "❗ Enter the total"))
    delivery, service = _amount(d.get("delivery") or 0), _amount(d.get("service") or 0)
    photo = _image_bytes(d["image"], JPEG) if d.get("image") else None
    shares = _split_shares(mode, people, total, delivery, service)
    if not rid:
        r = db.find_restaurant_any(typed)
        rid = r["id"] if r else db.add_hidden_restaurant(typed, uid)
    old_shares = {s["user_id"]: s["total"] for s in db.get_shares(oid)} if old else {}
    oid = db.save_split(oid, chat(), rid, payer, old["recorded_by"] if old else uid, meal_on, delivery, service, total, shares)
    if photo:
        _put(RECEIPTS / f"{oid}.jpg", photo)
    r = db.get_restaurant(rid)
    if old:
        await _split_changed(oid, uid, r, old_shares, old["creator_id"], {u: s["total"] for u, s in shares.items()}, payer)
        return oid
    for u, s in shares.items():
        if u in (uid, payer):
            continue
        await hub.notify(both(lambda: f"🧾 {name(uid)} سجّل قطة {rest_name(r)}", lambda: f"🧾 {name(uid)} split the {rest_name(r)} bill"),
                         both(lambda: f"نصيبك {app_money(s['total'])} — حوّله إلى {name(payer)}",
                              lambda: f"Your share is {app_money(s['total'])} — send it to {name(payer)}"),
                         order_url(oid), users=[u])
    if payer != uid:
        owed = sum(s["total"] for u, s in shares.items() if u != payer)
        await hub.notify(both(lambda: f"🧾 {name(uid)} سجّل قطة {rest_name(r)} دفعتها",
                              lambda: f"🧾 {name(uid)} recorded the {rest_name(r)} bill you paid"),
                         both(lambda: f"لك {app_money(owed)} عند الشباب", lambda: f"The others owe you {app_money(owed)}"),
                         order_url(oid), users=[payer])
    return oid


# ---------- votes ----------

OTHER = voting.OTHER
_closing = set()  # (vote, round) being closed, so the timer and a button don't both close it


def vote_label(v, opt, types=None):
    """voting.label in the request's language. Options stay Arabic type names / restaurant ids: people vote by index."""
    return type_name(opt, types) if v["status"] == "type" else rest_name(db.get_restaurant(int(opt)))


def vote_json(v, uid):
    results = voting.tally(v)
    mine = db.user_vote_choice(v["id"], v["round"], uid)
    types = type_names() if lang() == "en" else None
    return {"id": v["id"], "status": v["status"], "round": v["round"], "runoff": bool(v["runoff"]),
            "category": type_name(v["category"], types) if v["category"] else v["category"], "ends_at": v["ends_at"],
            "creator": user_json(v["creator_id"]), "is_creator": v["creator_id"] == uid,
            "options": [{"index": i, "label": vote_label(v, opt, types), "mine": opt == mine,
                         "voters": [user_json(u) for u in ids]} for i, (opt, ids) in enumerate(results)]}


def active_vote(uid):
    v = db.active_vote(chat())
    return vote_json(v, uid) if v else None


def _running_vote(vid):
    v = db.get_vote(vid)
    if not v or v["status"] not in ("type", "restaurant"):
        raise Error(tr("انتهى هذا التصويت", "This vote is over"))
    return v


async def create_vote(uid, type_minutes, rest_minutes, add_minutes, close_minutes):
    if db.active_vote(chat()):
        raise Error(tr("🗳 يوجد تصويت جارٍ بالفعل", "🗳 A vote is already running"))
    types = voting.type_options()
    if not types:
        raise Error(tr("لا توجد مطاعم بعد", "No restaurants yet"))
    if len(types) == 1 and len(voting.restaurant_options(types[0])) == 1:
        raise Error(tr("يوجد مطعم واحد فقط، افتح الطلب مباشرة", "There's only one restaurant, just start an order"))
    minutes = [int(type_minutes or 0), int(rest_minutes), int(add_minutes), int(close_minutes)]
    if min(minutes[1:3]) <= 0 or minutes[3] < 0 or minutes[0] < 0 or max(minutes) > 240:
        raise Error(tr("❗ اختر الأوقات", "❗ Pick the times"))
    vid = db.create_vote(chat(), uid, *minutes)
    if len(types) == 1:
        await start_restaurant_stage(vid, types[0])
    else:
        if minutes[0] <= 0:
            raise Error(tr("❗ اختر مدة تصويت النوع", "❗ Pick how long the food type vote runs"))
        await start_round(vid, "type", types, minutes[0])
    await hub.announce(chat(), f"🗳 <b>بدأنا تصويت جديد على أكل اليوم!</b>\n"
                               f"{escape(name(uid))} فتح التصويت، صوّت قبل {fmt_time(db.get_vote(vid)['ends_at'])} ⏰", "/#/vote")
    return vid


async def start_round(vid, status, options, minutes, cat=None, runoff=False):
    db.next_vote_round(vid, status, json.dumps(options, ensure_ascii=False), cat, runoff,
                       db.now() + minutes * 60)
    v = db.get_vote(vid)
    await hub.vote_round_started(vid)
    cat = cat or v["category"]
    await push_all(("⚖️ إعادة تصويت", "⚖️ Tie — vote again") if runoff else ("🗳 تصويت جديد", "🗳 New vote"),
                   both(lambda: f"صوّت على {'نوع الأكل' if status == 'type' else f'المطعم ({cat})'} قبل {fmt_time(v['ends_at'])}",
                        lambda: f"Vote on {'the food type' if status == 'type' else f'the restaurant ({type_name(cat)})'} "
                                f"before {fmt_time(v['ends_at'])}"), "/#/vote")


async def push_all(title, body, url):
    from . import push
    await push.send(None, title, body, url)


async def start_restaurant_stage(vid, cat):
    opts = voting.restaurant_options(cat)
    v = db.get_vote(vid)
    if not opts:
        db.set_vote_status(vid, "cancelled")
        await hub.notify(("❌ أُلغي التصويت", "❌ Vote cancelled"),
                         both(lambda: f"لا توجد مطاعم من نوع {cat}", lambda: f"No {type_name(cat)} restaurants"), "/",
                         group_html=f"❌ لا توجد مطاعم من نوع {escape(cat)}، أُلغي التصويت.")
    elif len(opts) == 1:
        await open_vote_order(vid, int(opts[0]))
    else:
        await start_round(vid, "restaurant", opts, v["rest_minutes"], cat=cat)


async def finish_round(vid, rnd):
    v = db.get_vote(vid)
    if (not v or v["round"] != rnd or v["status"] not in ("type", "restaurant")
            or (vid, rnd) in _closing):
        return
    _closing.add((vid, rnd))
    results = voting.tally(v)
    top = max((len(ids) for _, ids in results), default=0)
    if top == 0:
        db.set_vote_status(vid, "cancelled")
        await hub.vote_round_closed(v, "❌ لم يصوّت أحد، أُلغي التصويت.")
        await push_all(("❌ أُلغي التصويت", "❌ Vote cancelled"), ("لم يصوّت أحد", "Nobody voted"), "/")
        return
    tied = [opt for opt, ids in results if len(ids) == top]
    if len(tied) > 1 and not v["runoff"]:
        minutes = v["type_minutes"] if v["status"] == "type" else v["rest_minutes"]
        names = "، ".join(escape(voting.label(v, o)) for o in tied)
        await hub.vote_round_closed(v, f"⚖️ تعادل بين: <b>{names}</b> — نعيد التصويت بينهم فقط 👇")
        await start_round(vid, v["status"], tied, minutes, runoff=True)
        return
    win = random.choice(tied)
    note = "\n🎲 تعادل مرة أخرى، فاختار البوت عشوائياً" if len(tied) > 1 else ""
    await hub.vote_round_closed(v, f"🏆 الفائز: <b>{escape(voting.label(v, win))}</b>{note}")
    if v["status"] == "type":
        await start_restaurant_stage(vid, win)
    else:
        await open_vote_order(vid, int(win))


async def open_vote_order(vid, rid):
    v = db.get_vote(vid)
    cutoff = round_up_minute(db.now() + v["add_minutes"] * 60)
    soon = v["add_minutes"] <= config.CUTOFF_REMINDER_MINUTES
    # fees start free; the organizer sets them later in the bill editor
    oid = db.create_order(v["chat_id"], rid, v["creator_id"], cutoff,
                          cutoff + v["close_minutes"] * 60, 0, 0, soon)
    db.finish_vote(vid, oid)
    await hub.order_opened(oid)
    r = db.get_restaurant(rid)
    tags = " ".join(mention(u) for u in db.vote_voters(vid))
    await hub.notify(both(lambda: f"🍽 فاز {rest_name(r)} بالتصويت", lambda: f"🍽 {rest_name(r)} won the vote"),
                     (f"فُتح طلب #{oid}، أضف طلبك قبل {fmt_time(cutoff)} ⏰", f"Order #{oid} is open. Add yours before {fmt_time(cutoff)} ⏰"),
                     order_url(oid),
                     group_html=f"🍽 فاز <b>{escape(r['name'])}</b> بالتصويت وفُتح طلب #{oid}!\n"
                                f"{tags}\nأضيفوا طلباتكم قبل {fmt_time(cutoff)} ⏰", oid=oid)


async def cast(uid, vid, rnd, index):
    v = _running_vote(vid)
    if int(rnd) != v["round"]:
        raise Error(tr("انتهت هذه الجولة من التصويت", "This voting round is over"))
    opts = json.loads(v["options"])
    if not 0 <= int(index) < len(opts):
        raise Error(tr("خيار غير صحيح", "Invalid choice"))
    db.cast_ballot(vid, v["round"], uid, opts[int(index)])
    await hub.vote_changed(vid)


async def end_vote(uid, vid, rnd):
    v = _running_vote(vid)
    _creator(v, uid)
    if int(rnd) != v["round"]:
        raise Error(tr("انتهت هذه الجولة من التصويت", "This voting round is over"))
    await finish_round(vid, v["round"])


async def cancel_vote(uid, vid):
    v = _running_vote(vid)
    _creator(v, uid)
    db.set_vote_status(vid, "cancelled")
    await hub.vote_round_closed(v, "❌ ألغى المنظم التصويت.")


# ---------- money ----------

def pairs():
    return ledger.pair_net(db.obligations(chat()), db.confirmed_payments(chat()))


def owed(debtor, creditor):
    return sum(a for d, c, a in pairs() if d == debtor and c == creditor)


def payable(debtor, creditor):
    return owed(debtor, creditor) - db.pending_total(chat(), debtor, creditor)


def payment_json(p):
    return {"id": p["id"], "payer": user_json(p["payer_id"]), "payee": user_json(p["payee_id"]),
            "amount": p["amount"], "status": p["status"], "created_at": p["created_at"], "method": method_text(p["method"])}


REMIND_EVERY = 3 * 3600  # one "remind them" per person every 3 hours


def _reminded(creditor, debtor):
    t = db.last_reminder(creditor, debtor)
    return t if t and db.now() - t < REMIND_EVERY else None


def balance(uid):
    ps = pairs()
    owe = [{"user": user_json(c), "amount": a, "payable": payable(uid, c)} for d, c, a in ps if d == uid]
    due = [{"user": user_json(d), "amount": a, "payable": payable(d, uid), "reminded_at": _reminded(uid, d)}
           for d, c, a in ps if c == uid]
    shares = db.user_shares(chat(), uid)
    start, end = reports.month_bounds(*_this_month())
    month = [r for r in shares if start <= r["finalized_at"] < end]
    return {"net": sum(x["amount"] for x in due) - sum(x["amount"] for x in owe), "owe": owe, "due": due,
            "owe_total": sum(x["amount"] for x in owe), "due_total": sum(x["amount"] for x in due),
            "pending": [payment_json(p) for p in db.pending_payments_for(chat(), uid)],
            "month": {"spent": sum(r["total"] for r in month), "orders": len(month)},
            "activity": activity(uid, shares)}


def activity(uid, shares, limit=12):
    """What changed my balance, newest first: my share of each approved order, and transfers in and out."""
    out = [{"kind": "share", "at": r["finalized_at"], "amount": r["total"], "order_id": r["order_id"],
            "title": loc(r, "restaurant"), "who": user_json(r["creator_id"]), "mine": r["creator_id"] == uid}
           for r in shares[:limit]]
    for p in db.recent_payments(chat(), uid, limit):
        incoming = p["payee_id"] == uid
        out.append({"kind": "in" if incoming else "out", "at": p["decided_at"] or p["created_at"],
                    "amount": p["amount"], "method": method_text(p["method"]),
                    "who": user_json(p["payer_id"] if incoming else p["payee_id"])})
    return sorted(out, key=lambda a: -a["at"])[:limit]


def all_balances():
    ps = pairs()
    bal = sorted(ledger.net_balances(ps).items(), key=lambda kv: -kv[1])
    return {"balances": [{"user": user_json(u), "net": v} for u, v in bal if v],
            "debts": [{"from": user_json(d), "to": user_json(c), "amount": a}
                      for d, c, a in sorted(ps, key=lambda p: -p[2])]}


def _pay_method(payee, method):
    """The method the payer says they used: one of the payee's saved accounts, cash, or a typed name."""
    method = str(method or "").strip()
    if method == "cash":
        return CASH[0]  # stored in Arabic, shown through method_text
    if method.startswith("m:"):
        m = db.get_pay_method(int(method[2:]) if method[2:].isdigit() else 0)
        if not m or m["user_id"] != payee:
            raise Error(tr("اختر طريقة الدفع", "Pick a payment method"))
        label = m["label"] if m["kind"] == "other" and m["label"] else PAY_KINDS.get(m["kind"], m["kind"])
        return label + (f" ({m['account'][-4:]})" if m["account"] else "")
    if method.startswith("t:") and method[2:].strip():
        return method[2:].strip()[:30]
    raise Error(tr("❗ اختر عن طريق إيش حوّلت", "❗ Pick how you paid"))


async def pay(uid, payee, amount, method=None):
    payee = int(payee)
    a = _amount(amount, allow_zero=False)
    if a > payable(uid, payee):
        raise Error(tr(f"❗ المبلغ أكبر من المستحق ({app_money(payable(uid, payee))})",
                       f"❗ That's more than you owe ({app_money(payable(uid, payee))})"))
    via = _pay_method(payee, method)
    pid = db.add_payment(chat(), uid, payee, a, "pending", uid, via)
    await hub.notify(("💸 تأكيد استلام", "💸 Confirm payment"),
                     both(lambda: f"{name(uid)} يقول إنه حوّل لك {app_money(a)} عن طريق {via} — أكّد الاستلام",
                          lambda: f"{name(uid)} says they sent you {app_money(a)} via {method_text(via)} — confirm you got it"),
                     "/#/money", users=[payee])
    if hub.group_on():
        await hub._group(_group_payment_card, pid)


async def _group_payment_card(bot, pid):
    from .common import kb, send
    p = db.get_payment(pid)
    via = f" عن طريق {escape(p['method'])}" if p["method"] else ""
    m = await send(bot, p["chat_id"],
                   f"💸 {mention(p['payer_id'])} يقول إنه دفع <b>{money(p['amount'])}</b> لـ {mention(p['payee_id'])}{via}\n"
                   f"⏳ بانتظار تأكيد {escape(name(p['payee_id']))} — لن يتغير الرصيد قبل التأكيد.",
                   kb([[("✅ استلمت", f"y:ok:{pid}"), ("❌ لم أستلم", f"y:no:{pid}")],
                       [("🗑 إلغاء (للدافع)", f"y:del:{pid}")]]))
    db.set_payment_msg(pid, m.message_id)


async def remind(uid, debtor):
    """Someone who is owed money nudges the person who owes it: a push and a Telegram message."""
    debtor = int(debtor)
    due = owed(debtor, uid)
    if debtor == uid or due <= 0:
        raise Error(tr("ما عليه لك شي", "They don't owe you anything"))
    if _reminded(uid, debtor):
        left = REMIND_EVERY - (db.now() - db.last_reminder(uid, debtor))
        raise Error(tr(f"⏳ ذكّرته قبل شوي، تقدر تذكّره مرة ثانية بعد {max(1, left // 60)} د",
                       f"⏳ You just reminded them, you can again in {max(1, left // 60)} min"))
    db.set_reminder(uid, debtor)
    await hub.notify((f"🔔 تذكير من {name(uid)}", f"🔔 Reminder from {name(uid)}"),
                     both(lambda: f"عليك له {app_money(due)} — حوّلها من التطبيق 💳",
                          lambda: f"You owe them {app_money(due)} — pay in the app 💳"), "/#/money", users=[debtor])
    await hub.direct(debtor, f"🔔 <b>{escape(name(uid))}</b> يذكّرك: عليك له <b>{money(due)}</b>\n"
                             "افتح التطبيق ← حساباتي ← 💳 حوّل", "💳 افتح حساباتي", "/#/money")


async def receive(uid, payer, amount):
    payer = int(payer)
    a = _amount(amount, allow_zero=False)
    if a > payable(payer, uid):
        raise Error(tr(f"❗ المبلغ أكبر من المستحق ({app_money(payable(payer, uid))})",
                       f"❗ That's more than they owe ({app_money(payable(payer, uid))})"))
    db.add_payment(chat(), payer, uid, a, "confirmed", uid)
    left = owed(payer, uid)
    await hub.notify(("📥 تم تأكيد دفعتك", "📥 Payment confirmed"),
                     both(lambda: f"{name(uid)} أكد استلام {app_money(a)} منك", lambda: f"{name(uid)} confirmed getting {app_money(a)} from you"),
                     "/#/money", users=[payer],
                     group_html=f"📥 {mention(uid)} أكد استلام <b>{money(a)}</b> من {mention(payer)} ✅\n"
                                f"المتبقي: {money(left) if left else 'لا شيء 🎉'}")


async def decide_payment(uid, pid, action):
    p = db.get_payment(int(pid))
    if not p or p["status"] != "pending":
        raise Error(tr("تمت معالجة هذه الدفعة مسبقاً", "This payment was already handled"))
    payer, payee, a = p["payer_id"], p["payee_id"], p["amount"]
    if action in ("ok", "no") and uid != payee:
        raise Error(tr(f"التأكيد لـ {name(payee)} فقط", f"Only {name(payee)} can confirm"))
    if action == "del" and uid != payer:
        raise Error(tr(f"الإلغاء لـ {name(payer)} فقط", f"Only {name(payer)} can cancel"))
    if action == "ok":
        db.set_payment_status(p["id"], "confirmed")
        left = owed(payer, payee)
        text = (f"✅ {mention(payee)} أكد استلام <b>{money(a)}</b> من {mention(payer)}\n"
                f"تم تحديث الأرصدة. المتبقي: {money(left) if left else 'لا شيء 🎉'}")
        await hub.notify(("✅ تم تأكيد دفعتك", "✅ Payment confirmed"),
                         both(lambda: f"{name(payee)} أكد استلام {app_money(a)}", lambda: f"{name(payee)} confirmed getting {app_money(a)}"),
                         "/#/money", users=[payer])
    elif action == "no":
        db.set_payment_status(p["id"], "rejected")
        text = (f"❌ {mention(payee)} لم يؤكد استلام {money(a)} من {mention(payer)}.\n"
                "الرصيد لم يتغير — تواصلوا للتأكد.")
        await hub.notify(("❌ لم يُؤكَّد الاستلام", "❌ Payment not confirmed"),
                         both(lambda: f"{name(payee)} لم يؤكد استلام {app_money(a)}",
                              lambda: f"{name(payee)} didn't confirm getting {app_money(a)}"), "/#/money", users=[payer])
    elif action == "del":
        db.set_payment_status(p["id"], "cancelled")
        text = f"🗑 ألغى {escape(name(payer))} طلب تأكيد دفع {money(a)}."
    else:
        raise Error(tr("إجراء غير صحيح", "Invalid action"))
    if p["message_id"] and hub.group_on():
        from .common import safe_edit
        await hub._group(lambda b: safe_edit(b, p["chat_id"], p["message_id"], text))


# ---------- menu ----------

COVERS = Path(__file__).resolve().parent.parent / "webapp" / "covers"


LOGOS = COVERS.parent / "logos"
DISHES = COVERS.parent / "dishes"


def _pictures(folder, ext):
    return {int(f.stem): f"/{folder.name}/{f.name}?v={int(f.stat().st_mtime)}" for f in folder.glob(f"*.{ext}") if f.stem.isdigit()}


def covers():
    """{restaurant id: its photo} for the ones that have one in webapp/covers/<id>.jpg (from their delivery app page)."""
    return _pictures(COVERS, "jpg")


def logos():
    """{restaurant id: its logo} from webapp/logos/<id>.png."""
    return _pictures(LOGOS, "png")


def dish_photos():
    """{item id: its photo} from webapp/dishes/<item id>.jpg (taken from the restaurant's delivery app page)."""
    return _pictures(DISHES, "jpg")


# profile photos stay out of webapp/ so only signed-in people can load them (through /api/avatar/<id>)
AVATARS = COVERS.parent.parent / "avatars"
_avatars = None  # {user id: version}, read from disk once


def _avatar_versions():
    global _avatars
    if _avatars is None:
        _avatars = {int(f.stem): int(f.stat().st_mtime) for f in AVATARS.glob("*.jpg") if f.stem.isdigit()}
    return _avatars


def avatar_url(uid):
    v = _avatar_versions().get(uid)
    return f"/api/avatar/{uid}?v={v}" if v else ""


def avatar_file(uid):
    f = AVATARS / f"{int(uid)}.jpg"
    return f if f.is_file() else None


JPEG, PNG = b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"


def _image_bytes(image, magic):
    """A data URL or base64 from the app -> the image bytes, only if it really is that kind of image."""
    try:
        data = base64.b64decode(str(image or "").split(",", 1)[-1], validate=False)
    except ValueError:
        data = b""
    if not data.startswith(magic):
        raise Error(tr("❗ ما قدرت أقرأ الصورة، جرّب صورة ثانية", "❗ Couldn't read the image, try another one"))
    if len(data) > 3 * 1024 * 1024:
        raise Error(tr("❗ الصورة كبيرة، جرّب صورة أصغر", "❗ The image is too big, try a smaller one"))
    return data


pictures_saved = 0  # part of the app's change stamp: pictures live on disk, not in the database


def _put(path, data):
    global pictures_saved
    pictures_saved += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    if data is None:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_avatar(uid, image):
    """A new profile photo (JPEG), or none when image is empty."""
    f = AVATARS / f"{int(uid)}.jpg"
    _put(f, _image_bytes(image, JPEG) if image else None)
    vs = _avatar_versions()
    if image:
        vs[int(uid)] = int(f.stat().st_mtime)
    else:
        vs.pop(int(uid), None)
    return {"photo": avatar_url(int(uid))}


def save_restaurant_image(rid, kind, image):
    """The restaurant's logo (PNG) or banner photo (JPEG), or none when image is empty."""
    r = _restaurant(rid)
    if kind == "logo":
        f, magic = LOGOS / f"{r['id']}.png", PNG
    elif kind == "cover":
        f, magic = COVERS / f"{r['id']}.jpg", JPEG
    else:
        raise Error(tr("❗ نوع الصورة غير صحيح", "❗ Invalid image type"))
    _put(f, _image_bytes(image, magic) if image else None)
    return {"covers": covers(), "logos": logos()}


def restaurants():
    out = []
    deals = offers.best_by_restaurant()
    types = type_names() if lang() == "en" else None
    for r in db.list_restaurants():
        cfgs = builder.builders(r)
        items = [] if cfgs else db.list_items(r["id"])
        prices = [c["price"] for c in cfgs] if cfgs else [v["price"] for _, vs in items for v in vs if v["price"]]
        out.append({"id": r["id"], "name": rest_name(r), "shared": bool(r["shared"]), "types": types_of(r, types),
                    "items": sum(len(c["items"]) for c in cfgs) if cfgs else len(items), "builder": bool(cfgs),
                    "from": min(prices) if prices else None, "platform": r["platform"], "platform_name": platform_name(r),
                    "apps": apps(r), "link": r["link"], "offer": deals.get(r["id"])})
    return out


def favorites(uid):
    fs = db.favorites(uid)
    return {"r": [f["ref_id"] for f in fs if f["kind"] == "r"], "i": [f["ref_id"] for f in fs if f["kind"] == "i"]}


def toggle_favorite(uid, kind, ref_id):
    ref_id = int(ref_id)
    if kind == "r":
        _restaurant(ref_id)
    elif kind != "i" or not db.get_item(ref_id):
        raise Error(tr("غير موجود", "Not found"))
    return db.toggle_favorite(uid, kind, ref_id)


def _restaurant(rid):
    r = db.get_restaurant(int(rid))
    if not r or not r["active"]:
        raise Error(tr("المطعم غير موجود", "Restaurant not found"))
    return r


def restaurant(rid):
    r = _restaurant(rid)
    cfgs = builder.builders(r)
    return {"id": r["id"], "name": rest_name(r), "shared": bool(r["shared"]), "platform": r["platform"],
            "platform_name": platform_name(r), "platform_label": loc(r, "platform_label"), "apps": apps(r), "link": r["link"], "types": types_of(r),
            "menu": [] if cfgs else menu_json(r["id"]), **(_builders_json(cfgs) if cfgs else {"builder": None, "builders": []}),
            "offer": offers.best_by_restaurant().get(r["id"])}


def _builders_json(cfgs):
    """A build-your-own restaurant's builders for the app. `builder` (the first one) is for apps from before a
    restaurant could have several."""
    out = [builder.app_config(c) for c in cfgs]
    return {"builder": out[0], "builders": out}


def add_restaurant(uid, rest_name):
    rest_name = (rest_name or "").strip()[:60]
    if not rest_name:
        raise Error(tr("❗ اكتب اسم المطعم", "❗ Enter the restaurant name"))
    if db.find_restaurant(rest_name):
        raise Error(tr("❗ يوجد مطعم بهذا الاسم مسبقاً", "❗ A restaurant with this name already exists"))
    return db.add_restaurant(rest_name, uid)


def add_items(rid, text):
    _restaurant(rid)
    items, bad = menu.parse_lines(int(rid), text or "")
    if not items:
        raise Error(tr("❗ لم أفهم الأصناف. اكتب كل صنف في سطر، مثال: بيبسي 3",
                       "❗ Couldn't read the dishes. One dish per line, e.g. Pepsi 3"))
    added = updated = 0
    for parsed in items:
        if db.upsert_item(int(rid), *parsed):
            updated += 1
        else:
            added += 1
    return {"added": added, "updated": updated, "bad": bad}


def update_restaurant(rid, shared=None, types=None, platform=None, link=None, platform_label=None, platforms=None,
                      new_name=None):
    """`platforms`: every app we order it from, the main one first (or just `platform` for one).
    In English, the name, the typed app name and the types are saved as the English ones."""
    r = _restaurant(rid)
    en = lang() == "en"
    if new_name is not None:
        new_name = str(new_name).strip()[:60]
        if not new_name:
            raise Error(tr("❗ اكتب اسم المطعم", "❗ Enter the restaurant name"))
        if en:
            db.set_english("restaurants", r["id"], "name_en", new_name)
        else:
            same = db.find_restaurant(new_name)
            if same and same["id"] != r["id"]:
                raise Error("❗ يوجد مطعم بهذا الاسم مسبقاً")
            db.set_restaurant_name(r["id"], new_name)
    also = r["also"]
    if platforms is not None:
        if not isinstance(platforms, list) or not all(isinstance(k, str) for k in platforms):
            raise Error(tr("اختر تطبيق الطلب", "Pick the ordering app"))
        platforms = list(dict.fromkeys(k for k in platforms if k))
        if any(k not in PLATFORMS for k in platforms):
            raise Error(tr("اختر تطبيق الطلب", "Pick the ordering app"))
        platform, also = (platforms[0] if platforms else ""), ",".join(platforms[1:])
    elif platform is not None:
        also = ""
    if platform is not None or link is not None:
        platform = r["platform"] if platform is None else platform
        link = (r["link"] if link is None else link).strip()[:300]
        label = (r["platform_label"] if platform_label is None else platform_label).strip()[:30]
        label_en = r["platform_label_en"]
        if en and platform_label is not None:  # typed in English: the Arabic one stays (or is this, if empty)
            label_en, label = label, r["platform_label"] or label
        if platform and platform not in PLATFORMS:
            raise Error(tr("اختر تطبيق الطلب", "Pick the ordering app"))
        if "other" in [platform] + also.split(",") and not label:
            raise Error(tr("❗ اكتب اسم التطبيق أو طريقة الطلب", "❗ Enter the app name or how to order"))
        if link and not link.startswith("https://"):
            raise Error(tr("❗ الرابط لازم يبدأ بـ https://", "❗ The link must start with https://"))
        other = "other" in [platform] + also.split(",")
        db.set_platform(int(rid), platform, link, label if other else "", also)
        db.set_english("restaurants", int(rid), "platform_label_en", label_en if other else "")
    if shared is not None:
        db.set_shared(int(rid), bool(shared))
    if types is not None:
        typed, names = [c[:30] for c in split_categories(types)], type_names()
        if en:  # a known English type goes back to its Arabic name (the one votes use); a new one is kept as typed
            back = {e.casefold(): a for a, e in names.items()}
            ar = [back.get(t.casefold(), t) for t in typed]
            english = [t if a != t else names.get(t, t) for a, t in zip(ar, typed)]
        else:
            ar = typed
            english = [names.get(a, a) for a in ar] if any(a in names for a in ar if a != voting.OTHER) else []
        db.set_category(int(rid), "، ".join(ar))
        db.set_english("restaurants", int(rid), "category_en", ", ".join(english))


async def read_menu_photo(rid, image):
    """A menu photo (data URL or base64) -> draft menu lines for the person to review before saving."""
    r = _restaurant(rid)
    try:
        data = base64.b64decode(str(image or "").split(",", 1)[-1], validate=False)
    except ValueError:
        data = b""
    if len(data) < 1000:
        raise Error(tr("❗ اختر صورة المنيو", "❗ Pick a photo of the menu"))
    try:
        text, skipped = ocr.to_lines(await ocr.read_image(data))
    except ocr.OcrError as e:
        raise Error(str(e))
    if r["shared"]:  # headcount bills keep names only
        text = "\n".join(l if l.startswith("#") else re.sub(r"\s*(:.*|\s\S*\d\S*|\s\?)$", "", l)
                         for l in text.splitlines())
    if not text.strip():
        raise Error(tr("ما لقيت أصناف في الصورة، جرّب صورة أوضح وأقرب", "No dishes found in the photo, try a clearer, closer one"))
    return {"text": text, "items": sum(1 for l in text.splitlines() if not l.startswith("#")),
            "missing": text.count(" ?"), "skipped": skipped}


def _item(iid):
    it = db.get_item(int(iid))
    if not it:
        raise Error(tr("الصنف غير موجود", "Dish not found"))
    return it


def set_item_section(iid, section):
    """Move a dish to a section, named in either language: an existing one (by its Arabic or English name)
    keeps both names; a new one is saved as typed."""
    it = _item(iid)
    section = (section or "").strip()[:30]
    menu_items = [i for i, _ in db.list_items(it["restaurant_id"])]
    same = next((i["section"] for i in menu_items if section and section.casefold() in
                 (i["section"].casefold(), i["section_en"].casefold())), section)
    english = next((i["section_en"] for i in menu_items if same and i["section"] == same and i["section_en"]), "")
    db.set_item_section(it["id"], same, english)


def rename_item(iid, new_name):
    """In English this is the dish's English name; in Arabic its own name."""
    it = _item(iid)
    new_name = str(new_name or "").strip()[:60]
    if not new_name:
        raise Error(tr("❗ اكتب اسم الصنف", "❗ Enter the dish name"))
    if lang() == "en":
        db.set_english("items", it["id"], "name_en", new_name)
        return
    same = db.find_item(it["restaurant_id"], new_name)
    if same and same["id"] != it["id"]:
        raise Error("❗ يوجد صنف بهذا الاسم مسبقاً")
    db.set_item_name(it["id"], new_name)


def delete_item(iid):
    if not db.get_item(int(iid)):
        raise Error(tr("الصنف غير موجود", "Dish not found"))
    db.delete_item(int(iid))


def delete_restaurant(rid):
    _restaurant(rid)
    db.delete_restaurant(int(rid))


def food_types():
    """Every food type, as the app shows them (votes and filters use the restaurants' own types)."""
    types = voting.type_options()
    if lang() != "en":
        return types
    names = type_names()
    return sorted(dict.fromkeys(names.get(t, t) for t in types), key=str.casefold)


# ---------- reports ----------

def history(uid):
    out = []
    for o in db.finalized_orders(chat(), 20):
        share = db.get_share(o["id"], uid)
        out.append({"id": o["id"], "restaurant": loc(o, "restaurant"), "date": o["finalized_at"],
                    "creator": user_json(o["creator_id"]), "total": o["total"] or 0,
                    "share": share["total"] if share else None})
    return out


def unpaid_shares(orders, shares):
    """{(order id, user): what that user still owes its organizer for it}. orders newest first,
    shares = {order id: {user: share}}. Payments aren't tied to orders, so what is still owed
    counts against the newest orders first."""
    left = {(d, c): a for d, c, a in pairs()}  # still owed, per debtor and organizer
    unpaid = {}
    for o in orders:
        if o["status"] != "finalized":
            continue
        for u, total in shares[o["id"]].items():
            if u == o["creator_id"]:
                continue
            key = (u, o["creator_id"])
            take = min(total, left.get(key, 0))
            left[key] = left.get(key, 0) - take
            unpaid[(o["id"], u)] = take
    return unpaid


def order_unpaid(oid):
    orders = db.past_orders(chat(), 150)
    shares = defaultdict(dict)
    for s in db.shares_of([o["id"] for o in orders]):
        shares[s["order_id"]][s["user_id"]] = s["total"]
    return {u: a for (o, u), a in unpaid_shares(orders, shares).items() if o == oid}


def past_orders(uid, limit=150):
    """Every finished order with what it cost me and what is still unpaid."""
    orders = db.past_orders(chat(), limit)
    oids = [o["id"] for o in orders]
    shares = defaultdict(dict)
    for s in db.shares_of(oids):
        shares[s["order_id"]][s["user_id"]] = s["total"]
    sharing = defaultdict(list)  # line -> people who shared it
    for p in db.partners_of(oids):
        sharing[p["line_id"]].append(p["user_id"])
    mine, names = defaultdict(list), dish_names()
    for l in sorted(db.lines_of(oids, uid) + db.shared_lines_of(oids, uid), key=lambda l: l["id"]):
        eaters = [l["user_id"]] + sharing[l["id"]]
        part = dict(zip(eaters, ledger.split_equal(l["unit_price"] * l["qty"], len(eaters))))[uid]
        item, variant = dish(l["item_name"], l["variant_name"], names)
        mine[l["order_id"]].append({"name": item + (f" ({variant})" if variant else ""),
                                    "qty": l["qty"], "price": part,
                                    "with": [user_json(u) for u in eaters if u != uid]})
    unpaid = unpaid_shares(orders, shares)
    out, types = [], type_names() if lang() == "en" else None
    for o in orders:
        sh = shares[o["id"]]
        done = o["status"] == "finalized"
        item = {"id": o["id"], "restaurant": loc(o, "restaurant"), "restaurant_id": o["restaurant_id"],
                "types": types_of(o, types), "platform": o["platform"], "platform_name": platform_name(o), "apps": apps(o),
                "shared": bool(o["shared"]), "status": o["status"], "at": o["at"], "creator": user_json(o["creator_id"]),
                "total": sum(sh.values()), "people": len(sh), "delivery": o["delivery_fee"], "service": o["service_fee"],
                "kind": o["kind"], "meal_on": o["meal_on"],
                "me": None, "collect": None}
        if done and uid in sh:
            item["me"] = {"share": sh[uid], "items": mine[o["id"]],
                          "unpaid": 0 if o["creator_id"] == uid else unpaid.get((o["id"], uid), 0)}
        if done and o["creator_id"] == uid:
            debtors = [{"user": user_json(u), "share": t, "unpaid": unpaid.get((o["id"], u), 0)}
                       for u, t in sh.items() if u != uid]
            item["collect"] = {"total": sum(d["share"] for d in debtors),
                               "unpaid": sum(d["unpaid"] for d in debtors),
                               "people": sorted(debtors, key=lambda d: -d["unpaid"])}
        out.append(item)
    start, end = reports.month_bounds(*_this_month())
    joined = [x for x in out if x["me"]]
    return {"orders": out, "summary": {
        "joined": len(joined), "spent": sum(x["me"]["share"] for x in joined),
        "month": sum(x["me"]["share"] for x in joined if start <= x["at"] < end),
        "organized": sum(1 for x in out if x["collect"]),
        "owe": sum(x["me"]["unpaid"] for x in joined),
        "due": sum(x["collect"]["unpaid"] for x in out if x["collect"])}}


def count(n, one, two, few, many=None, en=None):
    """Arabic counting: طلب واحد، طلبين، 3 طلبات، 11 طلب. `en`: the English word ("order" -> 1 order, 3 orders)."""
    if en and lang() == "en":
        return f"{n} {en}" if n == 1 else f"{n} {en}s"
    return one if n == 1 else two if n == 2 else f"{n} {few}" if 3 <= n <= 10 else f"{n} {many or one.split()[0]}"


def _winners(scores, best=max):
    """{uid: score} -> the top score and everyone who has it."""
    if not scores:
        return None, []
    top = best(scores.values())
    return top, [u for u, v in scores.items() if v == top]


def _award(key, emoji, title, scores, value, best=max):
    top, who = _winners(scores, best)
    if not who:
        return None
    return {"key": key, "emoji": emoji, "title": title, "users": [user_json(u) for u in who[:3]], "value": value(top)}


def awards(year, mon):
    """The month's leaderboard: playful titles for who ordered, organized, spent and paid the most."""
    c, (start, end) = chat(), reports.month_bounds(year, mon)
    shares, lines = db.shares_between(c, start, end), db.lines_between(c, start, end)
    joined, spent, organized = defaultdict(set), defaultdict(int), defaultdict(set)
    for s in shares:
        joined[s["user_id"]].add(s["order_id"])
        spent[s["user_id"]] += s["total"]
    by_type, items = defaultdict(lambda: defaultdict(int)), defaultdict(int)
    for l in lines:
        organized[l["creator_id"]].add(l["order_id"])
        items[l["item_name"]] += l["qty"]
        for t in split_categories(l["category"]):
            by_type[t][l["user_id"]] += l["qty"]
    out = [
        _award("orders", "👑", tr("ملك الطلبات", "Order King"), {u: len(o) for u, o in joined.items()},
               lambda v: count(v, "طلب واحد", "طلبين", "طلبات", "طلب", en="order")),
        _award("organizer", "🧑‍🍳", tr("المنظّم الذهبي", "Golden Organizer"), {u: len(o) for u, o in organized.items()},
               lambda v: tr("نظّم ", "Organized ") + count(v, "طلب واحد", "طلبين", "طلبات", "طلب", en="order")),
        _award("spender", "💸", tr("أكبر صرف", "Big Spender"), dict(spent), app_money),
    ]
    if len(joined) >= 2:
        avg = {u: spent[u] // len(o) for u, o in joined.items() if len(o) >= 1}
        out.append(_award("saver", "🪙", tr("الأوفر", "Smart Saver"), avg, lambda v: tr("متوسط ", "Avg ") + app_money(v), best=min))
    delays = defaultdict(list)
    for p in db.payments_between(c, start, end):
        t = db.last_owed_order(c, p["payer_id"], p["payee_id"], p["created_at"])
        if t:
            delays[p["payer_id"]].append(p["created_at"] - t)
    if delays:
        out.append(_award("payer", "⚡", tr("أسرع واحد يدفع", "Fastest Payer"), {u: sum(d) // len(d) for u, d in delays.items()},
                          lambda v: tr("خلال ", "within ") + (f"{max(1, v // 60)} {tr('د', 'min')}" if v < 3600 else
                                                              f"{v // 3600} {tr('س', 'h')}" if v < 86400 else
                                                              f"{v // 86400} {tr('يوم', 'd')}"), best=min))
    types = type_names() if lang() == "en" else None
    for t, people in sorted(by_type.items(), key=lambda kv: -sum(kv[1].values()))[:3]:
        out.append(_award(f"type:{t}", typ_emoji(t), tr(f"ملك {t}", f"{type_name(t, types)} King"), dict(people),
                          lambda v: count(v, "مرة وحدة", "مرتين", "مرات", "مرة", en="time")))
    votes = {b["user_id"]: b["n"] for b in db.ballots_between(c, start, end)}
    if votes:
        out.append(_award("voter", "🗳", tr("صوت الشعب", "Voice of the People"), votes,
                          lambda v: count(v, "صوت واحد", "صوتين", "أصوات", "صوت", en="vote")))
    top_item = max(items.items(), key=lambda kv: kv[1]) if items else None
    return {"awards": [a for a in out if a],
            "top_item": {"name": dish(top_item[0], "", dish_names())[0], "qty": top_item[1]} if top_item else None}


def typ_emoji(t):
    for words, e in (("شاورما|shawarma", "🌯"), ("برجر|برقر|burger", "🍔"), ("بيتزا|pizza", "🍕"), ("باستا|معكرونة|pasta", "🍝"),
                     ("رز|كبسة|مندي|بخاري|rice|kabsa|mandi", "🍛"), ("دجاج|بروست|chicken|broast", "🍗"),
                     ("مشاوي|مشوي|grill", "🍢"), ("بحري|سمك|روبيان|seafood|fish|shrimp", "🦐"),
                     ("قهوة|كافيه|coffee|cafe", "☕"), ("آيس|ايس|حلى|حلويات|ice cream|dessert", "🍦"),
                     ("فطور|فول|breakfast", "🥙")):
        if re.search(words, t, re.I):
            return e
    return "🍽"


def this_month():
    t = datetime.now(config.TZ)
    return t.year, t.month


MONTHS_EN = ["January", "February", "March", "April", "May", "June",
             "July", "August", "September", "October", "November", "December"]


def month_title(year, mon):
    return f"{tr(reports.MONTHS[mon - 1], MONTHS_EN[mon - 1])} {year}"


def month(year, mon):
    rows = db.shares_between(chat(), *reports.month_bounds(year, mon))
    per_user, per_restaurant = defaultdict(int), defaultdict(set)
    for r in rows:
        per_user[r["user_id"]] += r["total"]
        per_restaurant[loc(r, "restaurant")].add(r["order_id"])
    return {"year": year, "month": mon, "title": month_title(year, mon),
            "orders": len({r["order_id"] for r in rows}), "total": sum(per_user.values()),
            "people": [{"user": user_json(u), "total": v} for u, v in sorted(per_user.items(), key=lambda kv: -kv[1])],
            "restaurants": [{"name": n, "orders": len(ids)}
                            for n, ids in sorted(per_restaurant.items(), key=lambda kv: -len(kv[1]))[:5]],
            **awards(year, mon)}


# ---------- timers (run by the bot's job queue every 30 seconds) ----------

def confirmed_line(oid):
    people = participants(oid)
    return tr(f" · {len(people) - len(unconfirmed(oid))} من {len(people)} أكدوا",
              f" · {len(people) - len(unconfirmed(oid))} of {len(people)} confirmed") if people else ""


async def tick():
    t = db.now()
    for o in db.running_orders():
        oid = o["id"]
        r = db.get_restaurant(o["restaurant_id"])
        if o["status"] == "open":
            left = o["add_cutoff"] - t
            if not o["reminded"] and 0 < left <= config.CUTOFF_REMINDER_MINUTES * 60:
                db.set_reminded(oid)
                mins = max(1, left // 60)
                await hub.notify((f"⏰ باقي {mins} دقائق", f"⏰ {mins} min left"),
                                 both(lambda: f"آخر وقت للإضافة في طلب {rest_name(r)} "
                                              f"الساعة {fmt_time(o['add_cutoff'])}{confirmed_line(oid)}",
                                      lambda: f"Last call to add to the {rest_name(r)} order is "
                                              f"{fmt_time(o['add_cutoff'])}{confirmed_line(oid)}"), order_url(oid),
                                 group_html=f"⏰ باقي {mins} دقائق على آخر وقت للإضافة "
                                            f"في طلب #{oid} من <b>{escape(r['name'])}</b>! "
                                            "اضغط ➕ أضف طلبي على البطاقة", oid=oid)
                waiting = unconfirmed(oid)
                if waiting:
                    await hub.notify(both(lambda: f"⚠️ ما أكدت طلبك من {rest_name(r)}",
                                          lambda: f"⚠️ You haven't confirmed your {rest_name(r)} order"),
                                     (f"باقي {mins} دقائق — أكّده وإلا ما ينحسب", f"{mins} min left — confirm it or it won't count"),
                                     order_url(oid), users=waiting)
            if not o["last_call"] and 0 < left <= 120:
                db.set_flag(oid, "last_call")
                await hub.notify(both(lambda: f"🔥 آخر فرصة! {rest_name(r)}", lambda: f"🔥 Last chance! {rest_name(r)}"),
                                 both(lambda: f"باقي دقيقتين وتقفل الإضافة{confirmed_line(oid)}",
                                      lambda: f"Adding closes in 2 minutes{confirmed_line(oid)}"),
                                 order_url(oid), ttl=180)
                waiting = unconfirmed(oid)
                if waiting:
                    await hub.notify(("🚨 باقي دقيقتين وما أكدت طلبك", "🚨 2 minutes left and you haven't confirmed"),
                                     both(lambda: f"{rest_name(r)} — أكّده الحين وإلا ما ينحسب",
                                          lambda: f"{rest_name(r)} — confirm now or it won't count"),
                                     order_url(oid), users=waiting, ttl=180)
            if left <= 0:
                await drop_unconfirmed(oid)
                db.set_status(oid, "locked")
                await hub.order_changed(oid)
                people = len(participants(oid))
                await hub.notify(both(lambda: f"⛔ توقفت الإضافة — {rest_name(r)}", lambda: f"⛔ Adding closed — {rest_name(r)}"),
                                 (f"{people} مشاركين. اتصل بالمطعم الآن 📞", f"{people} people in. Place the order now 📞"),
                                 order_url(oid), users=[o["creator_id"]],
                                 group_html=f"⛔ توقفت الإضافة على طلب #{oid} ({people} مشاركين).\n"
                                            f"{mention(o['creator_id'])} يمكنك الآن طلب الأكل من المطعم 📞",
                                 oid=oid)
        if t >= o["close_at"]:
            db.set_status(oid, "closed")
            await hub.order_changed(oid)
            await hub.notify(both(lambda: f"🔒 أُغلق طلب {rest_name(r)}", lambda: f"🔒 {rest_name(r)} order closed"),
                             ("راجع الفاتورة ثم اعتمدها ✅", "Review the bill, then approve it ✅"), order_url(oid),
                             users=[o["creator_id"]],
                             group_html=f"🔒 أُغلق طلب #{oid}. {mention(o['creator_id'])} راجع الفاتورة 🧾 "
                                        "ثم اعتمدها ✅ ليتم حساب نصيب كل شخص", oid=oid)
    for o in db.food_on_the_way():
        left = o["eta_at"] - t
        # once, 5 minutes before; not for a short ETA (the "on the way" message said it) or an old forgotten order
        if left <= 300 and left > -600 and o["eta_at"] - o["ordered_at"] > 300:
            db.set_flag(o["id"], "near_sent")
            r = db.get_restaurant(o["restaurant_id"])
            await hub.notify(both(lambda: f"🛵 الأكل قرّب يوصل! {rest_name(r)}", lambda: f"🛵 Food's almost here! {rest_name(r)}"),
                             (f"يوصل خلال {max(1, left // 60)} دقايق تقريباً (الساعة {fmt_time(o['eta_at'])}) — جهّز نفسك 😋",
                              f"Arriving in about {max(1, left // 60)} min ({fmt_time(o['eta_at'])}) — get ready 😋"),
                             order_url(o["id"]), users=participants(o["id"]), ttl=900)
    for v in db.running_votes():
        if t >= v["ends_at"]:
            await finish_round(v["id"], v["round"])


async def debt_reminder():
    from . import push
    owes = defaultdict(list)
    for d, c, a in pairs():
        owes[d].append((c, a))
    for d, debts in owes.items():
        await push.send([d], ("🔔 تذكير بالمستحقات", "🔔 Payment reminder"),
                        both(lambda: f"عليك {app_money(sum(a for _, a in debts))}: "
                                     + "، ".join(f"{name(c)} {app_money(a)}" for c, a in debts),
                             lambda: f"You owe {app_money(sum(a for _, a in debts))}: "
                                     + ", ".join(f"{name(c)} {app_money(a)}" for c, a in debts)), "/#/money")


async def monthly_summary():
    now = datetime.now(config.TZ)
    year, mon = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    await push_all(("📅 ملخص الشهر", "📅 Monthly recap"),
                   both(lambda: f"ملخص {month_title(year, mon)} جاهز", lambda: f"Your {month_title(year, mon)} recap is ready"),
                   f"/#/month/{year}/{mon}")


# ---------- people ----------

def person_json(u):
    return {"id": u["id"], "name": u["name"], "username": u["username"], "title": u["title"], "bio": u["bio"],
            "last_seen": u["last_seen"], "online": bool(u["last_seen"] and db.now() - u["last_seen"] < ONLINE),
            "photo": avatar_url(u["id"])}


def stats(uid):
    rows = db.user_shares(chat(), uid)
    start, end = reports.month_bounds(*_this_month())
    by_rest = defaultdict(int)
    for r in rows:
        by_rest[loc(r, "restaurant")] += 1
    total, names = sum(r["total"] for r in rows), dish_names()
    return {"orders": len(rows), "total": total, "avg": total // len(rows) if rows else 0,
            "month": sum(r["total"] for r in rows if start <= r["finalized_at"] < end),
            "organized": db.organized_count(chat(), uid),
            "last": rows[0]["finalized_at"] if rows else None,
            "restaurants": [{"name": n, "orders": c} for n, c in sorted(by_rest.items(), key=lambda kv: -kv[1])[:3]],
            "items": [{"name": dish(r["name"], "", names)[0], "qty": r["qty"]} for r in db.user_top_items(chat(), uid, 3)]}


def _this_month():
    t = datetime.now(config.TZ)
    return t.year, t.month


def team():
    people = [person_json(u) for u in db.list_users()]
    counts = defaultdict(int)
    for r in db.shares_between(chat(), 0, 2 ** 40):
        counts[r["user_id"]] += 1
    for p in people:
        p["orders"] = counts[p["id"]]
    people.sort(key=lambda p: (not p["online"], -(p["last_seen"] or 0), -p["orders"]))
    return people


def method_json(m):
    return {"id": m["id"], "kind": m["kind"], "label": (m["label"] if m["kind"] == "other" and m["label"]
                                                else pay_kinds().get(m["kind"], m["kind"])), "holder": m["holder"],
            "account": m["account"], "iban": m["iban"], "note": m["note"]}


def profile(uid, me):
    u = db.get_user(int(uid))
    if not u:
        raise Error(tr("الشخص غير موجود", "Person not found"))
    uid = u["id"]
    favs = favorites(uid)["r"]
    rests = {r["id"]: rest_name(r) for r in db.list_restaurants()}
    return {"user": person_json(u), "me": uid == me, "stats": stats(uid),
            "methods": [method_json(m) for m in db.pay_methods(uid)],
            "favorites": [{"id": i, "name": rests[i]} for i in favs if i in rests],
            "history": [{"id": r["order_id"], "restaurant": loc(r, "restaurant"), "date": r["finalized_at"],
                         "total": r["total"]} for r in db.user_shares(chat(), uid)[:100]],
            "i_owe": owed(me, uid) if uid != me else 0, "owes_me": owed(uid, me) if uid != me else 0}


def save_profile(uid, title, bio):
    db.set_profile(uid, (title or "").strip()[:40], (bio or "").strip()[:200])


def save_pay_method(uid, d):
    kind = d.get("kind")
    if kind not in PAY_KINDS:
        raise Error(tr("اختر البنك أو المحفظة", "Pick the bank or wallet"))
    label = str(d.get("label") or "").strip()[:30] if kind == "other" else ""
    if kind == "other" and not label:
        raise Error(tr("❗ اكتب اسم طريقة الدفع", "❗ Enter the payment method's name"))
    account = str(d.get("account") or "").strip()[:40]
    iban = str(d.get("iban") or "").replace(" ", "").upper()[:34]
    if not account and not iban:
        raise Error(tr("❗ اكتب رقم الحساب / الجوال أو الآيبان", "❗ Enter the account / phone number or the IBAN"))
    if iban and not (iban.startswith("SA") and len(iban) == 24 and iban[2:].isdigit()):
        raise Error(tr("❗ الآيبان السعودي يبدأ بـ SA وطوله 24 خانة", "❗ A Saudi IBAN starts with SA and is 24 characters"))
    mid = int(d.get("id") or 0)
    if mid and (not db.get_pay_method(mid) or db.get_pay_method(mid)["user_id"] != uid):
        raise Error(tr("غير موجود", "Not found"))
    return db.save_pay_method(uid, mid, kind, str(d.get("holder") or "").strip()[:60], account, iban,
                              str(d.get("note") or "").strip()[:100], label)


def delete_pay_method(uid, mid):
    db.delete_pay_method(uid, int(mid))


# ---------- offers ----------

def offers_page(uid):
    return {"active": offers.listing(uid)}


def _offer(oid):
    o = db.get_offer(int(oid))
    if not o:
        raise Error(tr("العرض غير موجود", "Offer not found"))
    return o


async def add_offer(uid, text):
    """An offer pasted by hand, from anywhere: kept even when it isn't obviously about food."""
    text = (text or "").translate(offers.DIGITS).strip()
    if len(text) < 6:
        raise Error(tr("❗ الصق نص العرض", "❗ Paste the offer text"))
    o = offers.parse_offer(text[:2000], rests=db.list_restaurants(), manual=True)
    if not o:
        raise Error(tr("❗ ما فهمت العرض، اكتب اسم المطعم والخصم", "❗ Couldn't read the offer, include the restaurant and the discount"))
    o.update(posted_at=db.now(), photo="", manual_by=uid, part=0)
    oid = offers.store(o, None, "", None)
    if not oid:
        raise Error(tr("👍 العرض هذا موجود عندنا", "👍 We already have this offer"))
    return oid


def report_offer(uid, oid):
    """"The code doesn't work": hidden once two people say so (or the one who added it by hand)."""
    o = _offer(oid)
    db.report_offer(o["id"], uid)
    n = len(db.offer_reports([o["id"]]))
    if n >= offers.REPORTS_TO_HIDE or o["manual_by"] == uid:
        db.set_offer_status(o["id"], "dead")
        return True
    return False
