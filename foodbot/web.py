"""The PWA: static files from webapp/ and a JSON API under /api, served inside the bot's event loop.

Sign-in goes through the bot: the app gets a one-time code, the person opens the bot with it,
confirms, and the app's next poll turns the code into a session cookie.
"""
import gzip
import hashlib
import hmac
import json
import logging
import secrets
from urllib.parse import parse_qsl
from datetime import datetime
from pathlib import Path

from aiohttp import web

from . import config, db, hub, importer, push, service
from .common import LANG, parse_clock, round_up_minute, tr
from .service import Error

log = logging.getLogger(__name__)

STATIC = Path(__file__).resolve().parent.parent / "webapp"
COOKIE = "fs"
LOGIN_TTL = 600  # seconds a sign-in code stays valid
routes = web.RouteTableDef()


# ---------- plumbing ----------

def ok(data=None):
    return web.json_response({"ok": True, "data": data}, dumps=_dumps)


def _dumps(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


def uid_of(request):
    return request["uid"]


async def body(request):
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


PUBLIC = ("/api/login/",)
AS_COOKIE = "fs_as"  # test mode: the teammate the tester is acting as
VIEW_COOKIE = "fs_view"  # admin: the teammate whose app the admin is looking at (read-only)
VIEW_WRITES = ("/api/admin/view", "/api/lang")  # the only writes allowed while viewing as someone
_seen = {}  # uid -> last time last_seen was written, so it's written at most once a minute


_touches = 0  # database changes that were only "last seen" updates: they don't move the stamp


def touch(uid):
    global _touches
    if db.now() - _seen.get(uid, 0) >= 60:
        _seen[uid] = db.now()
        c = db.conn()
        before = c.total_changes
        db.touch_user(uid)
        _touches += c.total_changes - before


BOOT = secrets.token_hex(3)


def stamp():
    """Changes whenever anything is written: the app redraws and refetches only when this moves.
    data_version also moves when another process (an import script) writes to the database.
    Someone merely opening the app (their "last seen") is not a change, or every phone would refetch every minute."""
    c = db.conn()
    return f"{BOOT}-{c.total_changes - _touches}-{c.execute('PRAGMA data_version').fetchone()[0]}-{service.pictures_saved}"


def _gzip(request, resp):
    if "gzip" in request.headers.get("Accept-Encoding", "") and resp.body is not None and len(resp.body) > 1024:
        resp.enable_compression(web.ContentCoding.gzip)
    return resp


@web.middleware
async def api_middleware(request, handler):
    path = request.path
    lang = request.headers.get("X-Lang", "")
    LANG.set(lang if lang in ("ar", "en") else "ar")  # for this request only: tr(), names, errors
    if not path.startswith("/api/"):
        resp = await handler(request)
        if path in ("/", "/sw.js", "/index.html", "/fix", "/admin", "/admin/"):
            resp.headers["Cache-Control"] = "no-cache"
        elif request.query.get("v") or path.startswith("/icons/"):
            # file names carry ?v=N, so a new version is a new address: browsers may keep them for good
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp
    if request.method in ("POST", "DELETE") and request.content_type != "application/json":
        return web.json_response({"ok": False, "error": "bad request"}, status=400)
    if not path.startswith(PUBLIC):
        uid = db.session_user(request.cookies.get(COOKIE, ""))
        if not uid:
            return web.json_response({"ok": False, "error": "login"}, status=401)
        if config.TEST_MODE:
            if uid != config.TEST_USER:
                return web.json_response({"ok": False, "error": "maintenance"}, status=503)
            acting = request.cookies.get(AS_COOKIE, "")
            if acting.isdigit() and db.get_user(int(acting)):
                uid = int(acting)
        request["real_uid"] = uid
        viewing = request.cookies.get(VIEW_COOKIE, "")
        if uid in config.ADMIN_IDS and viewing.isdigit() and int(viewing) != uid and db.get_user(int(viewing)):
            if request.method in ("POST", "DELETE") and not path.startswith(VIEW_WRITES):
                return web.json_response({"ok": False, "error": tr("👁 أنت تشوف التطبيق من عنده بس، ما تقدر تعدّل باسمه",
                                                                   "👁 You're viewing their app — you can't make changes as them")},
                                         status=403, dumps=_dumps)
            uid = int(viewing)  # not touched: looking at someone's app doesn't make them "online"
        else:
            touch(uid)
        request["uid"] = uid
    try:
        resp = await handler(request)
        resp.headers["X-Stamp"] = stamp()
        return _gzip(request, resp)
    except Error as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400, dumps=_dumps)
    except (ValueError, TypeError, KeyError):
        log.exception("bad input")
        return web.json_response({"ok": False, "error": tr("❗ بيانات غير صحيحة", "❗ Invalid data")}, status=400, dumps=_dumps)
    except web.HTTPException:
        raise
    except Exception:
        log.exception("api error")
        return web.json_response({"ok": False, "error": tr("حدث خطأ، حاول مرة أخرى", "Something went wrong, try again")},
                                 status=500, dumps=_dumps)


# ---------- sign-in ----------

@routes.post("/api/login/start")
async def login_start(request):
    code = secrets.token_urlsafe(18)
    db.add_login_code(code)
    username = hub.bot.username if hub.bot else ""
    mini = f"https://t.me/{username}?startapp=home" if username and await hub.main_app_on() else None
    return ok({"code": code, "link": f"https://t.me/{username}?start=login_{code}", "mini": mini})


def telegram_user(init_data):
    """Verify the data Telegram hands a Mini App when it opens (signed with the bot token) -> its user."""
    fields = dict(parse_qsl(init_data or "", keep_blank_values=True))
    sent = fields.pop("hash", "")
    if not sent or not config.BOT_TOKEN:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), sent):
        return None
    if db.now() - int(fields.get("auth_date") or 0) > 86400:
        return None
    try:
        return json.loads(fields.get("user") or "")
    except ValueError:
        return None


async def in_group(uid):
    if not config.GROUP_ID or hub.bot is None:
        return True
    try:
        return (await hub.bot.get_chat_member(config.GROUP_ID, uid)).status in (
            "creator", "administrator", "member", "restricted")
    except Exception:
        return False


@routes.post("/api/login/telegram")
async def login_telegram(request):
    """Opened from Telegram (Mini App): signed in straight away, no codes or buttons."""
    u = telegram_user((await body(request)).get("init_data"))
    if not u or not u.get("id"):
        return web.json_response({"ok": False, "error": "login"}, status=401)
    uid = int(u["id"])
    if config.TEST_MODE and uid != config.TEST_USER:
        return web.json_response({"ok": False, "error": "maintenance"}, status=503)
    if not await in_group(uid):
        raise Error(tr("⛔ التطبيق متاح فقط لأعضاء مجموعة الطلبات", "⛔ The app is only for members of the orders group"))
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or str(uid)
    db.upsert_user(uid, name, u.get("username"))
    return signed_in(uid)


def signed_in(uid):
    token = secrets.token_urlsafe(32)
    db.add_session(token, uid)
    resp = ok({"done": True})
    resp.set_cookie(COOKIE, token, max_age=365 * 86400, httponly=True, samesite="Lax",
                    secure=config.APP_URL.startswith("https://"), path="/")
    return resp


@routes.get("/api/login/poll")
async def login_poll(request):
    row = db.get_login_code(request.query.get("code", ""))
    if not row or row["created_at"] < db.now() - LOGIN_TTL:
        return web.json_response({"ok": False, "error": "expired"}, status=410)
    if not row["user_id"]:
        return ok({"done": False})
    db.delete_login_code(row["code"])
    return signed_in(row["user_id"])


@routes.post("/api/logout")
async def logout(request):
    db.delete_session(request.cookies.get(COOKIE, ""))
    resp = ok()
    resp.del_cookie(COOKIE, path="/")
    return resp


@routes.get("/api/me")
async def me(request):
    uid = uid_of(request)
    return ok({"user": service.user_json(uid), "vapid": push.public_key(),
               "currency": tr(config.CURRENCY, "SAR"), "tz": str(config.TZ),
               "platforms": service.platforms(), "pay_kinds": service.pay_kinds(), "covers": service.covers(), "logos": service.logos(),
               "importer": importer.label(),
               "reminder_minutes": config.CUTOFF_REMINDER_MINUTES,
               "test": {"tester": config.TEST_USER} if config.TEST_MODE else None,
               "admin": {"id": request["real_uid"], "viewing": uid if uid != request["real_uid"] else None}
               if request["real_uid"] in config.ADMIN_IDS else None})


@routes.post("/api/lang")
async def set_lang(request):
    """The app's language, so push notifications come in it too. An admin viewing someone's app saves their own."""
    lang = (await body(request)).get("lang")
    if lang not in ("ar", "en"):
        raise Error(tr("اختر اللغة", "Pick a language"))
    db.set_lang(request["real_uid"], lang)
    return ok()


@routes.post("/api/admin/view")
async def admin_view(request):
    """An admin opens the app as a teammate (read-only), or goes back to their own (uid 0)."""
    if request["real_uid"] not in config.ADMIN_IDS:
        raise Error(tr("للأدمن بس", "Admins only"))
    uid = int((await body(request)).get("uid") or 0)
    resp = ok()
    if uid and uid != request["real_uid"] and db.get_user(uid):
        resp.set_cookie(VIEW_COOKIE, str(uid), httponly=True, samesite="Lax", secure=request.secure)
    else:
        resp.del_cookie(VIEW_COOKIE)
    return resp


@routes.post("/api/test/as")
async def act_as(request):
    """Test mode: switch which teammate the tester is acting as (0 = themself)."""
    if not config.TEST_MODE:
        raise Error("not in test mode")
    uid = int((await body(request)).get("uid") or 0)
    resp = ok()
    if uid and uid != config.TEST_USER and db.get_user(uid):
        resp.set_cookie(AS_COOKIE, str(uid), httponly=True, samesite="Lax", secure=request.secure)
    else:
        resp.del_cookie(AS_COOKIE)
    return resp


@routes.get("/api/home")
async def home(request):
    uid = uid_of(request)
    b = service.balance(uid)
    return ok({"orders": service.active_orders(uid), "vote": service.active_vote(uid),
               "net": b["net"], "pending": sum(1 for p in b["pending"] if p["payee"]["id"] == uid),
               "board": service.awards(*service.this_month())["awards"][:3]})


@routes.get("/api/latest")
async def latest(request):
    return ok(service.latest_order(uid_of(request)))


# ---------- orders ----------

@routes.post("/api/orders")
async def new_order(request):
    """cutoff: {"minutes": 30} or {"clock": "12:30"}; close: {"after": 10} or {"clock": "12:45"}."""
    d = await body(request)
    cut, close = d.get("cutoff") or {}, d.get("close") or {}
    if cut.get("clock"):
        cutoff = parse_clock(str(cut["clock"]))
        if not cutoff:
            raise Error(tr("❗ اكتب وقتاً قادماً لآخر وقت للإضافة", "❗ Pick a future time as the deadline to add"))
    else:
        cutoff = round_up_minute(db.now() + int(cut.get("minutes", 0)) * 60)
    if close.get("clock"):
        close_at = parse_clock(str(close["clock"]))
        if not close_at:
            raise Error(tr("❗ اكتب وقتاً قادماً للإغلاق", "❗ Pick a time in the future for closing"))
    else:
        close_at = cutoff + int(close.get("after", 0)) * 60
    oid = await service.create_order(uid_of(request), int(d["restaurant_id"]), cutoff, close_at,
                                     d.get("delivery") or 0, d.get("service") or 0)
    return ok({"id": oid})


@routes.post("/api/splits")
async def new_split(request):
    """A bill paid outside the app. See service.save_split for the body."""
    return ok({"id": await service.save_split(uid_of(request), await body(request))})


@routes.post(r"/api/splits/{oid:\d+}")
async def edit_split(request):
    return ok({"id": await service.save_split(uid_of(request), await body(request), int(request.match_info["oid"]))})


@routes.delete(r"/api/splits/{oid:\d+}")
async def delete_split(request):
    await service.delete_split(uid_of(request), int(request.match_info["oid"]))
    return ok()


@routes.get("/api/orders/{oid}")
async def get_order(request):
    return ok(service.order_detail(int(request.match_info["oid"]), uid_of(request)))


@routes.post("/api/orders/{oid}/lines")
async def add_line(request):
    d = await body(request)
    oid = int(request.match_info["oid"])
    if d.get("options") is not None:  # a built dish (build-your-own restaurants)
        await service.add_line(uid_of(request), oid, note=d.get("note", ""), options=d["options"],
                               partners=_ids(d.get("partners")))
    elif d.get("custom_name") is not None:
        await service.add_line(uid_of(request), oid, qty=d.get("qty", 1), note=d.get("note", ""),
                               custom_name=d["custom_name"], custom_price=d.get("custom_price"),
                               save=bool(d.get("save")), partners=_ids(d.get("partners")))
    else:
        await service.add_line(uid_of(request), oid, d.get("variant_id"), d.get("qty", 1), d.get("note", ""),
                               partners=_ids(d.get("partners")))
    return ok()


def _ids(v):
    if v is None:
        return ()
    if not isinstance(v, list) or len(v) > 10:
        raise service.Error(tr("اختر شخص من الفريق", "Pick someone from the team"))
    return [int(x) for x in v]


@routes.post("/api/lines/{lid}/bowl")
async def update_bowl(request):
    d = await body(request)
    await service.update_bowl(uid_of(request), int(request.match_info["lid"]), d.get("options"))
    return ok()


@routes.post("/api/lines/{lid}/partners")
async def invite_partner(request):
    d = await body(request)
    await service.invite_partner(uid_of(request), int(request.match_info["lid"]), int(d.get("user_id") or 0))
    return ok()


@routes.post("/api/lines/{lid}/answer")
async def answer_partner(request):
    d = await body(request)
    await service.answer_partner(uid_of(request), int(request.match_info["lid"]), bool(d.get("accept")))
    return ok()


@routes.post("/api/lines/{lid}/unshare")
async def unshare(request):
    d = await body(request)
    await service.remove_partner(uid_of(request), int(request.match_info["lid"]), int(d.get("user_id") or 0))
    return ok()


@routes.post("/api/orders/{oid}/pick")
async def pick(request):
    d = await body(request)
    await service.shared_pick(uid_of(request), int(request.match_info["oid"]), d.get("item_id"))
    return ok()


@routes.post("/api/lines/{lid}")
async def change_line(request):
    d = await body(request)
    await service.change_line(uid_of(request), int(request.match_info["lid"]), d.get("qty"), d.get("note"))
    return ok()


ORDER_ACTIONS = {"leave": service.leave, "close": service.close_order, "cancel": service.cancel_order,
                 "finalize": service.finalize, "confirm": service.confirm}


@routes.post("/api/orders/{oid}/{action:(leave|close|cancel|finalize|confirm)}")
async def order_action(request):
    await ORDER_ACTIONS[request.match_info["action"]](uid_of(request), int(request.match_info["oid"]))
    return ok()


@routes.post("/api/orders/{oid}/ordered")
async def ordered(request):
    d = await body(request)
    await service.mark_ordered(uid_of(request), int(request.match_info["oid"]), d["minutes"])
    return ok()


@routes.post("/api/orders/{oid}/extend")
async def extend(request):
    d = await body(request)
    return ok(await service.extend_order(uid_of(request), int(request.match_info["oid"]), d.get("minutes", 0)))


@routes.post("/api/orders/{oid}/nudge")
async def nudge(request):
    return ok(await service.nudge_unconfirmed(uid_of(request), int(request.match_info["oid"])))


@routes.post("/api/orders/{oid}/arrived")
async def arrived(request):
    await service.mark_arrived(uid_of(request), int(request.match_info["oid"]))
    return ok()


@routes.post("/api/orders/{oid}/eaters")
async def add_eater(request):
    d = await body(request)
    await service.add_eater(uid_of(request), int(request.match_info["oid"]), d.get("user_id"), d.get("variant_id"),
                            d.get("item_id"), d.get("custom_name"), d.get("custom_price"), d.get("qty", 1),
                            d.get("share_line"), d.get("options"))
    return ok()


@routes.post("/api/orders/{oid}/fees")
async def fees(request):
    d = await body(request)
    await service.bill_fees(uid_of(request), int(request.match_info["oid"]),
                            d.get("delivery"), d.get("service"), d.get("total"))
    return ok()


@routes.post("/api/orders/{oid}/receipt")
async def read_receipt(request):
    d = await body(request)
    return ok(await service.read_receipt(uid_of(request), int(request.match_info["oid"]), d.get("image")))


@routes.post("/api/orders/{oid}/receipt/apply")
async def apply_receipt(request):
    d = await body(request)
    return ok(await service.apply_receipt(uid_of(request), int(request.match_info["oid"]), d.get("prices"),
                                          d.get("delivery"), d.get("service")))


@routes.get("/api/orders/{oid}/receipt.jpg")
async def receipt_photo(request):
    uid_of(request)
    f = service.receipt_file(request.match_info["oid"]) if request.match_info["oid"].isdigit() else None
    if not f:
        raise web.HTTPNotFound()
    return web.Response(body=f.read_bytes(), content_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@routes.post("/api/bill-lines/{lid}")
async def bill_line(request):
    d = await body(request)
    await service.bill_line(uid_of(request), int(request.match_info["lid"]), d.get("price"),
                            bool(d.get("toggle")), d.get("note"))
    return ok()


# ---------- votes ----------

@routes.get("/api/vote")
async def get_vote(request):
    return ok({"vote": service.active_vote(uid_of(request)), "types": service.food_types()})


@routes.post("/api/vote")
async def new_vote(request):
    d = await body(request)
    vid = await service.create_vote(uid_of(request), d.get("type", 0), d["rest"], d["add"], d["close"])
    return ok({"id": vid})


@routes.post("/api/vote/{vid}/cast")
async def cast(request):
    d = await body(request)
    await service.cast(uid_of(request), int(request.match_info["vid"]), d["round"], d["index"])
    return ok()


@routes.post("/api/vote/{vid}/end")
async def end_vote(request):
    d = await body(request)
    await service.end_vote(uid_of(request), int(request.match_info["vid"]), d["round"])
    return ok()


@routes.post("/api/vote/{vid}/cancel")
async def cancel_vote(request):
    await service.cancel_vote(uid_of(request), int(request.match_info["vid"]))
    return ok()


# ---------- money ----------

@routes.get("/api/money")
async def money(request):
    return ok(service.balance(uid_of(request)))


@routes.get("/api/balances")
async def balances(request):
    return ok(service.all_balances())


@routes.post("/api/pay")
async def pay(request):
    d = await body(request)
    await service.pay(uid_of(request), d["to"], d["amount"], d.get("method"))
    return ok()


@routes.post("/api/remind")
async def remind(request):
    d = await body(request)
    await service.remind(uid_of(request), d.get("to"))
    return ok()


@routes.post("/api/receive")
async def receive(request):
    d = await body(request)
    await service.receive(uid_of(request), d["from"], d["amount"])
    return ok()


@routes.post("/api/payments/{pid}")
async def decide(request):
    d = await body(request)
    await service.decide_payment(uid_of(request), int(request.match_info["pid"]), d.get("action"))
    return ok()


# ---------- menu ----------

@routes.get("/api/restaurants")
async def restaurants(request):
    return ok({"restaurants": service.restaurants(), "types": service.food_types(),
               "favs": service.favorites(uid_of(request))})


@routes.post("/api/restaurants")
async def add_restaurant(request):
    d = await body(request)
    return ok({"id": service.add_restaurant(uid_of(request), d.get("name"))})


# bring a restaurant in from a delivery app (an optional add-on, see importer.py)
@routes.get("/api/import/search")
async def import_search(request):
    return ok({"results": await importer.search(request.query.get("q"))})


@routes.get("/api/import/{vid}")
async def import_menu(request):
    return ok(await importer.menu(request.match_info["vid"]))


@routes.post("/api/import/{vid}")
async def import_add(request):
    d = await body(request)
    return ok(await importer.add(uid_of(request), request.match_info["vid"], d.get("skip")))


@routes.get("/api/restaurants/{rid}/bowls")
async def past_bowls(request):
    return ok({"bowls": service.past_bowls(uid_of(request), int(request.match_info["rid"]), request.query.get("builder") or None)})


@routes.get("/api/restaurants/{rid}")
async def restaurant(request):
    return ok({**service.restaurant(request.match_info["rid"]), "favs": service.favorites(uid_of(request))})


@routes.post("/api/restaurants/{rid}")
async def update_restaurant(request):
    d = await body(request)
    service.update_restaurant(request.match_info["rid"], d.get("shared"), d.get("types"), d.get("platform"),
                              d.get("link"), d.get("platform_label"), d.get("platforms"), d.get("name"))
    return ok()


@routes.delete("/api/restaurants/{rid}")
async def delete_restaurant(request):
    service.delete_restaurant(request.match_info["rid"])
    return ok()


@routes.post("/api/restaurants/{rid}/items")
async def add_items(request):
    d = await body(request)
    return ok(service.add_items(request.match_info["rid"], d.get("text")))


@routes.post("/api/restaurants/{rid}/photo")
async def menu_photo(request):
    d = await body(request)
    return ok(await service.read_menu_photo(request.match_info["rid"], d.get("image")))


@routes.post("/api/restaurants/{rid}/image")
async def restaurant_image(request):
    d = await body(request)
    return ok(service.save_restaurant_image(request.match_info["rid"], d.get("kind"), d.get("image")))


@routes.post("/api/items/{iid}")
async def item_section(request):
    """{"section": ...} moves the dish to a section, {"name": ...} renames it."""
    d = await body(request)
    if "name" in d:
        service.rename_item(request.match_info["iid"], d["name"])
    if "section" in d or "name" not in d:
        service.set_item_section(request.match_info["iid"], d.get("section"))
    return ok()


@routes.post("/api/favorites")
async def favorite(request):
    d = await body(request)
    return ok({"on": service.toggle_favorite(uid_of(request), d.get("kind"), d["id"])})


@routes.delete("/api/items/{iid}")
async def delete_item(request):
    service.delete_item(request.match_info["iid"])
    return ok()


# ---------- offers ----------

@routes.get("/api/offers")
async def offers_page(request):
    return ok(service.offers_page(uid_of(request)))


@routes.post("/api/offers")
async def add_offer(request):
    d = await body(request)
    return ok({"id": await service.add_offer(uid_of(request), d.get("text"))})


@routes.post("/api/offers/{oid}/report")
async def report_offer(request):
    return ok({"hidden": service.report_offer(uid_of(request), request.match_info["oid"])})


# ---------- people ----------

@routes.get("/api/team")
async def team(request):
    return ok(service.team())


@routes.get("/api/users/{uid}")
async def profile(request):
    return ok(service.profile(request.match_info["uid"], uid_of(request)))


@routes.post("/api/profile")
async def save_profile(request):
    d = await body(request)
    service.save_profile(uid_of(request), d.get("title"), d.get("bio"))
    return ok()


@routes.post("/api/profile/photo")
async def save_avatar(request):
    d = await body(request)
    return ok(service.save_avatar(uid_of(request), d.get("image")))


@routes.get("/api/avatar/{uid}")
async def avatar(request):
    f = service.avatar_file(request.match_info["uid"]) if request.match_info["uid"].isdigit() else None
    if not f:
        raise web.HTTPNotFound()
    return web.Response(body=f.read_bytes(), content_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@routes.post("/api/pay-methods")
async def save_method(request):
    return ok({"id": service.save_pay_method(uid_of(request), await body(request))})


@routes.delete("/api/pay-methods/{mid}")
async def delete_method(request):
    service.delete_pay_method(uid_of(request), request.match_info["mid"])
    return ok()


# ---------- reports ----------

@routes.get("/api/history")
async def history(request):
    return ok(service.history(uid_of(request)))


@routes.get("/api/past")
async def past(request):
    return ok(service.past_orders(uid_of(request)))


@routes.get("/api/month")
async def month(request):
    now = datetime.now(config.TZ)
    y = int(request.query.get("y", now.year))
    m = int(request.query.get("m", now.month))
    if not 1 <= m <= 12:
        raise Error(tr("شهر غير صحيح", "Invalid month"))
    return ok(service.month(y, m))


# ---------- push ----------

@routes.post("/api/push/subscribe")
async def subscribe(request):
    d = await body(request)
    sub = d.get("subscription") or {}
    keys = sub.get("keys") or {}
    if not sub.get("endpoint", "").startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise Error(tr("اشتراك غير صحيح", "Invalid subscription"))
    db.add_push_sub(uid_of(request), sub["endpoint"], keys["p256dh"], keys["auth"])
    return ok()


@routes.post("/api/push/test")
async def push_test(request):
    await push.send([uid_of(request)], ("🔔 تجربة", "🔔 Test"), ("الإشعارات تعمل ✅", "Notifications are working ✅"), "/")
    return ok()


@routes.get("/api/stamp")
async def get_stamp(request):
    return ok(stamp())


# ---------- static ----------

_FILES = {}


def _text_file(name, ctype):
    """index.html, app.js and app.css from memory, gzipped once per change (the tunnel is the slow part)."""
    async def handler(request):
        f = STATIC / name
        mtime = f.stat().st_mtime
        cached = _FILES.get(name)
        if not cached or cached[0] != mtime:
            raw = f.read_bytes()
            cached = _FILES[name] = (mtime, raw, gzip.compress(raw, 6))
        if "gzip" in request.headers.get("Accept-Encoding", ""):
            return web.Response(body=cached[2], content_type=ctype, charset="utf-8",
                                headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        return web.Response(body=cached[1], content_type=ctype, charset="utf-8")
    return handler


routes.get("/")(_text_file("index.html", "text/html"))
routes.get("/index.html")(_text_file("index.html", "text/html"))
# A page that clears the app's saved copies and reopens it, for phones stuck on an old saved page.
# /admin/ is an old link some phones saved from this address; /api/login/fix gets past even an old service worker
# (it never touches /api)
for _path in ("/fix", "/admin", "/admin/", "/api/login/fix"):
    routes.get(_path)(_text_file("fix.html", "text/html"))
routes.get("/app.js")(_text_file("app.js", "application/javascript"))
routes.get("/app.css")(_text_file("app.css", "text/css"))
routes.get("/sw.js")(_text_file("sw.js", "application/javascript"))
routes.get("/bowl.js")(_text_file("bowl.js", "application/javascript"))  # the bowl builder's drawing, loaded on demand


def build():
    app = web.Application(middlewares=[api_middleware], client_max_size=8 * 1024 * 1024)  # menu photos
    app.add_routes(routes)
    app.router.add_static("/", STATIC, show_index=False)
    return app


async def start():
    """Start the web server; returns the runner so the caller can stop it."""
    runner = web.AppRunner(build(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", config.WEB_PORT).start()
    log.info("Web app on http://127.0.0.1:%s (public: %s)", config.WEB_PORT, config.APP_URL)
    return runner
