"""The web app end to end: real HTTP requests to the aiohttp app on a temporary database.

Push notifications and Telegram messages are captured instead of sent.
"""
import base64
import itertools
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GROUP_ID", "")

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from foodbot import builder, config, db, hub, push, service, web  # noqa: E402

real_send = push.send

ORG, MEM, OTHER = 9101, 9102, 9103  # organizer, member, someone else
NAMES = {ORG: "Omar Org", MEM: "Mona Member", OTHER: "Sami Other"}
SEQ = itertools.count(1)


class FakeBot:
    username = "test_orders_bot"

    def __init__(self):
        self.sent = []
        self.mini_app = False  # Mini App set up in BotFather
        self.members = set()

    async def get_me(self):
        return SimpleNamespace(has_main_web_app=self.mini_app, api_kwargs={})

    async def get_chat_member(self, chat_id, uid):
        return SimpleNamespace(status="member" if uid in self.members else "left")

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append((chat_id, text, reply_markup))
        return SimpleNamespace(message_id=len(self.sent))


class WebBase(unittest.IsolatedAsyncioTestCase):
    """Setup and helpers shared by the web tests (no tests of its own)."""

    async def asyncSetUp(self):
        self.pushes = []

        self.sounds = []

        self.raw_pushes = []  # (uids, title, body) as sent: a text or (Arabic, English)

        async def fake_push(uids, title, body, url="/", exclude=(), ttl=3600, sound="chime"):
            self.raw_pushes.append((uids, title, body))
            self.pushes.append((uids, push.text_in(title, "ar"), push.text_in(body, "ar")))
            self.sounds.append((push.text_in(title, "ar"), sound))
        self._saved = (real_send, hub.bot, config.GROUP_FEATURES, config.GROUP_ANNOUNCE, config.GROUP_ID)
        push.send = fake_push
        hub.bot = self.bot = FakeBot()
        config.GROUP_FEATURES, config.GROUP_ANNOUNCE, config.GROUP_ID = False, True, -100777
        config.ADMIN_IDS = set()
        for uid, n in NAMES.items():
            db.upsert_user(uid, n, None)
            db.add_session(f"tok{uid}{id(self)}", uid)
        # no open orders or votes left over from other tests
        db.conn().execute("UPDATE orders SET status='cancelled' WHERE status IN ('open','locked','closed')")
        db.conn().execute("UPDATE votes SET status='cancelled' WHERE status NOT IN ('done','cancelled')")
        db.conn().execute("DELETE FROM reminders")
        db.conn().execute("UPDATE users SET lang='ar'")
        db.conn().commit()
        self.client = TestClient(TestServer(web.build()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        push.send, hub.bot, config.GROUP_FEATURES, config.GROUP_ANNOUNCE, config.GROUP_ID = self._saved

    # ---------- helpers ----------

    def cookie(self, uid):
        return {"Cookie": f"fs=tok{uid}{id(self)}"}

    async def call(self, uid, path, data=None, method=None, lang=None):
        method = method or ("POST" if data is not None else "GET")
        r = await self.client.request(method, "/api" + path, json=data if data is not None else None,
                                      headers={**self.cookie(uid), **({"X-Lang": lang} if lang else {})})
        return await r.json()

    async def ok(self, uid, path, data=None, method=None, lang=None):
        j = await self.call(uid, path, data, method, lang)
        self.assertTrue(j["ok"], f"{path}: {j}")
        return j["data"]

    async def fails(self, uid, path, data=None, contains=None, lang=None):
        j = await self.call(uid, path, data, lang=lang)
        self.assertFalse(j["ok"], f"{path} should fail: {j}")
        if contains:
            self.assertIn(contains, j["error"])
        return j["error"]

    async def restaurant(self, menu="# برجر\nبرجر دجاج 15\nبطاطس: صغير 5، كبير 8\n# مشروبات\nبيبسي 3"):
        rid = (await self.ok(ORG, "/restaurants", {"name": f"مطعم تجربة {next(SEQ)}"}))["id"]
        await self.ok(ORG, f"/restaurants/{rid}/items", {"text": menu})
        return rid

    async def order(self, rid, delivery="6"):
        return (await self.ok(ORG, "/orders", {"restaurant_id": rid, "cutoff": {"minutes": 30}, "close": {"after": 0},
                                              "delivery": delivery, "service": "0"}))["id"]

    def variant(self, od, item, size=""):
        it = next(i for i in od["menu"] if i["name"] == item)
        return next(v["id"] for v in it["variants"] if v["name"] == size)

    def line_of(self, od, uid):
        return next(l for l in od["lines"] if l["user"]["id"] == uid)

    # ---------- basics ----------


class WebTest(WebBase):
    async def test_auth_and_bad_requests(self):
        r = await self.client.get("/api/me")
        self.assertEqual(r.status, 401)
        r = await self.client.post("/api/orders", data="x", headers=self.cookie(ORG))
        self.assertEqual(r.status, 400)
        me = await self.ok(ORG, "/me")
        self.assertEqual(me["user"]["id"], ORG)
        self.assertIn("sab", me["pay_kinds"])
        self.assertIn("other", me["platforms"])

    async def test_static_files_are_compressed_and_cached(self):
        r = await self.client.get("/app.js?v=1", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "gzip")
        self.assertIn("immutable", r.headers.get("Cache-Control", ""))
        self.assertIn("function render", await r.text())
        r = await self.client.get("/", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.headers.get("Cache-Control"), "no-cache")
        self.assertIn("app.js?v=", await r.text())

    async def test_stamp_moves_only_on_writes(self):
        r1 = await self.client.get("/api/stamp", headers=self.cookie(ORG))
        r2 = await self.client.get("/api/restaurants", headers=self.cookie(ORG))
        self.assertEqual(r1.headers["X-Stamp"], r2.headers["X-Stamp"])
        await self.restaurant()
        r3 = await self.client.get("/api/stamp", headers=self.cookie(ORG))
        self.assertNotEqual(r1.headers["X-Stamp"], r3.headers["X-Stamp"])
        web._seen.pop(MEM, None)  # someone opening the app saves their "last seen", which is not news
        r4 = await self.client.get("/api/stamp", headers=self.cookie(MEM))
        self.assertEqual(r3.headers["X-Stamp"], r4.headers["X-Stamp"])

    # ---------- restaurants and menus ----------

    async def test_import_not_available_without_addon(self):
        """The public code has no importer: the app is told so, and the import calls answer a clear error."""
        from foodbot import importer
        saved, importer.addon = importer.addon, None
        try:
            self.assertIsNone((await self.ok(ORG, "/me"))["importer"])
            await self.fails(ORG, "/import/search?q=pizza", None, "غير متاح")
            await self.fails(ORG, "/import/5", None, "Import isn't available", lang="en")
            await self.fails(ORG, "/import/5", {"skip": []}, "غير متاح")
        finally:
            importer.addon = saved

    async def test_import_uses_the_addon(self):
        """With an add-on, the app gets its name and note, and the calls reach it with who asked."""
        from foodbot import importer
        calls = []

        async def search(q):
            calls.append(("search", q))
            return [{"id": 5, "title": "Pizza Place"}]

        async def menu(vid):
            calls.append(("menu", vid))
            return {"id": int(vid), "name": "Pizza Place", "sections": []}

        async def add(uid, vid, skip):
            calls.append(("add", uid, vid, skip))
            return {"id": 1, "items": 3}
        fake = SimpleNamespace(NAME=("تطبيق تجربة", "Test App"), NOTE=("ملاحظة", "A note"), search=search, menu=menu, add=add)
        saved, importer.addon = importer.addon, fake
        try:
            self.assertEqual((await self.ok(ORG, "/me"))["importer"], {"name": "تطبيق تجربة", "note": "ملاحظة"})
            self.assertEqual((await self.ok(ORG, "/me", lang="en"))["importer"], {"name": "Test App", "note": "A note"})
            self.assertEqual((await self.ok(ORG, "/import/search?q=pizza"))["results"][0]["title"], "Pizza Place")
            self.assertEqual((await self.ok(ORG, "/import/5"))["name"], "Pizza Place")
            self.assertEqual(await self.ok(MEM, "/import/5", {"skip": [1]}), {"id": 1, "items": 3})
            self.assertEqual(calls, [("search", "pizza"), ("menu", "5"), ("add", MEM, "5", [1])])
        finally:
            importer.addon = saved

    # ---------- bowl builder restaurants ----------

    async def bowl_restaurant(self, salad=False):
        """A restaurant with menus/example-bowl.json as its builder (bowl 20 SAR, 10% off), and with salad=True
        menus/example-salad.json as a second one (salad 18 SAR, 10% off)."""
        rid = await self.restaurant()
        menus = Path(__file__).resolve().parent.parent / "menus"
        bowl = json.loads((menus / "example-bowl.json").read_text(encoding="utf-8"))
        if salad:
            db.set_builder(rid, json.dumps([{**bowl, "id": "bowl"},
                                            json.loads((menus / "example-salad.json").read_text(encoding="utf-8"))]))
        else:
            db.set_builder(rid, json.dumps(bowl))
        return rid

    BOWL = {"base": ["white"], "protein": ["chicken"], "addon": ["lettuce", "tomato", "kale", "avocado"],
            "dressing": ["tahini"], "side": True}  # 20 + 8 + 2 (tomato) + 4 (avocado) = 34, 10% off = 30.60

    async def test_bowl_restaurant_takes_only_built_bowls(self):
        rid = await self.bowl_restaurant()
        r = await self.ok(MEM, f"/restaurants/{rid}")
        self.assertEqual((r["menu"], r["builder"]["name"], r["builder"]["price"], r["builder"]["discount"]),
                         ([], "اصنع البول بنفسك", 2000, 10))
        self.assertEqual([s["key"] for s in r["builder"]["sections"]], ["base", "protein", "addon", "dressing"])
        self.assertEqual((await self.ok(MEM, f"/restaurants/{rid}", lang="en"))["builder"]["sections"][0]["items"][0]["name"], "White Rice")
        listed = next(x for x in (await self.ok(MEM, "/restaurants"))["restaurants"] if x["id"] == rid)
        self.assertEqual((listed["from"], listed["builder"]), (2000, True))
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual((od["menu"], od["builder"]["free_addons"]), ([], 2))
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["item"], line["price"], line["qty"]), ("اصنع البول بنفسك", 3060, 1))
        self.assertEqual(line["bowl"]["text"], ["الرز: رز أبيض", "البروتين: دجاج مشوي", "الإضافات: خس، طماطم، كيل",
                                                "إضافات مميزة: أفوكادو", "الصوص: طحينة (على جنب)"])
        self.assertEqual(line["bowl"]["kiosk"][0], "Base: White Rice")  # the menu's own names, for ordering
        self.assertEqual((line["bowl"]["total"], line["bowl"]["picks"]["side"]), (3400, True))
        en = self.line_of(await self.ok(MEM, f"/orders/{oid}", lang="en"), MEM)
        self.assertEqual((en["item"], en["bowl"]["text"][-1]), ("Build Your Own Bowl", "Sauce: Tahini (on the side)"))
        # no dishes or typed items here, and the bowl's rules hold
        await self.fails(MEM, f"/orders/{oid}/lines", {"custom_name": "شي", "custom_price": "5"}, "البول")
        await self.fails(MEM, f"/orders/{oid}/lines", {"options": {**self.BOWL, "base": []}}, "اختر من الرز")
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": {"base": ["brown", "nope"]}, "qty": 3})  # one bowl a line
        self.assertEqual([l["qty"] for l in (await self.ok(MEM, f"/orders/{oid}"))["lines"]], [1, 1])
        # a normal restaurant doesn't take bowls
        oid2 = await self.order(await self.restaurant())
        await self.fails(MEM, f"/orders/{oid2}/lines", {"options": self.BOWL})

    async def test_editing_a_bowl_and_past_bowls(self):
        rid = await self.bowl_restaurant()
        oid = await self.order(rid)
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})
        lid = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)["id"]
        await self.fails(OTHER, f"/lines/{lid}/bowl", {"options": self.BOWL})  # not theirs
        await self.ok(MEM, f"/lines/{lid}/bowl", {"options": {"base": ["brown", "white"], "dressing": ["ranch", "tahini"]}})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["id"], line["price"]), (lid, round((2000 + 300 + 200) * 0.9)))
        self.assertEqual(line["bowl"]["text"][0], "الرز: رز بني، رز أبيض (نص ونص)")
        # a second bowl, then the same one again: past bowls lists each bowl once, newest first, with how often
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})
        past = (await self.ok(MEM, f"/restaurants/{rid}/bowls"))["bowls"]
        self.assertEqual([(b["n"], b["pay"]) for b in past], [(2, 3060), (1, 2250)])
        self.assertEqual(past[0]["picks"]["addon"], ["lettuce", "tomato", "kale", "avocado"])
        await self.fails(MEM, f"/lines/{lid}", {"qty": 2}, "طبق")  # one bowl per line
        r = await self.ok(MEM, f"/restaurants/{rid}")
        self.assertEqual(r["builder"]["sample"]["addon"], ["lettuce", "tomato", "avocado"])  # where a first bowl starts
        self.assertEqual((await self.ok(OTHER, f"/restaurants/{rid}/bowls"))["bowls"], [])
        # once the order is locked, bowls can't be changed
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.fails(MEM, f"/lines/{lid}/bowl", {"options": self.BOWL})

    async def test_more_than_one_of_an_ingredient(self):
        rid = await self.bowl_restaurant()
        oid = await self.order(rid)
        two = {"base": ["white"], "protein": ["chicken"], "addon": ["corn"], "qty": {"white": 2, "chicken": 2, "corn": 3}}
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": two})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        # 2nd rice 3, chicken 8 x2, corn: 2 of the 3 included, the 3rd 2; then 10% off
        self.assertEqual(line["price"], round((2000 + 300 + 1600 + 200) * 0.9))
        self.assertEqual(line["bowl"]["picks"]["qty"], {"white": 2, "chicken": 2, "corn": 3})
        self.assertEqual(line["bowl"]["kiosk"][:3], ["Base: White Rice ×2", "Protein: Grilled Chicken ×2", "Add-ons: Corn ×3"])
        # the same bowl with a different amount is a different past bowl
        await self.ok(MEM, f"/lines/{line['id']}/bowl", {"options": {**two, "qty": {"corn": 3}}})
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": two})
        past = (await self.ok(MEM, f"/restaurants/{rid}/bowls"))["bowls"]
        self.assertEqual([b["picks"]["qty"] for b in past], [{"white": 2, "chicken": 2, "corn": 3}, {"corn": 3}])
        await self.fails(MEM, f"/orders/{oid}/lines", {"options": {**two, "qty": {"corn": 6}}}, "5")
        self.assertEqual((await self.ok(MEM, f"/restaurants/{rid}"))["builder"]["max_each"], 5)

    async def test_organizer_builds_a_bowl_for_someone_who_ate_with_us(self):
        rid = await self.bowl_restaurant()
        oid = await self.order(rid)
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "options": {"base": ["white"]}})
        line = self.line_of(await self.ok(ORG, f"/orders/{oid}"), OTHER)
        self.assertEqual((line["price"], line["bowl"]["text"]), (1800, ["الرز: رز أبيض", "الصوص: بدون"]))
        # the bill photo matches dishes by name, which a bowl doesn't have: bowls stay out of it
        self.assertEqual([g for g in service._dish_groups(oid) if "البول" in g["item"]], [])

    SALAD = {"builder": "salad", "base": ["romaine", "kale"], "protein": ["chicken"], "addon": ["cucumber", "tomato", "corn"],
             "premium": ["feta", "avocado"], "dressing": ["ranch"], "side": True}
    # 18 + kale 5 + chicken 7 + tomato 2 (corn and cucumber free) + feta 2 (avocado free) = 34, 10% off = 30.60

    async def test_a_restaurant_with_a_bowl_and_a_salad(self):
        rid = await self.bowl_restaurant(salad=True)
        r = await self.ok(MEM, f"/restaurants/{rid}")
        self.assertEqual([(b["id"], b["name"], b["emoji"]) for b in r["builders"]],
                         [("bowl", "اصنع البول بنفسك", "🍚"), ("salad", "اصنع السلطة بنفسك", "🥗")])
        self.assertEqual(r["builder"]["id"], "bowl")  # what apps from before several builders read
        self.assertEqual([s["key"] for s in r["builders"][1]["sections"]],
                         ["base", "protein", "addon", "premium", "garnish", "dressing"])
        listed = next(x for x in (await self.ok(MEM, "/restaurants"))["restaurants"] if x["id"] == rid)
        self.assertEqual((listed["from"], listed["items"], listed["builder"]), (1800, 12 + 15, True))
        oid = await self.order(rid)
        self.assertEqual([b["id"] for b in (await self.ok(MEM, f"/orders/{oid}"))["builders"]], ["bowl", "salad"])
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.SALAD})
        await self.ok(MEM, f"/orders/{oid}/lines", {"options": self.BOWL})  # no builder named: the first one
        salad, bowl = [l for l in (await self.ok(MEM, f"/orders/{oid}"))["lines"] if l["user"]["id"] == MEM]
        self.assertEqual((salad["item"], salad["price"], salad["bowl"]["builder"]), ("اصنع السلطة بنفسك", 3060, "salad"))
        self.assertEqual(salad["bowl"]["text"], ["الأساس: خس روماني، كيل", "البروتين: دجاج مشوي", "الإضافات: خيار، طماطم، ذرة",
                                                 "إضافات فاخرة: جبنة فيتا، أفوكادو", "الصلصات: رانش (على جنب)"])
        self.assertEqual(salad["bowl"]["kiosk"][0], "Base: Romaine, Kale")
        self.assertEqual((bowl["item"], bowl["price"], bowl["bowl"]["builder"]), ("اصنع البول بنفسك", 3060, "bowl"))
        # editing keeps a dish's own builder: the salad's rules, never the bowl's
        await self.ok(MEM, f"/lines/{salad['id']}/bowl", {"options": {"base": ["rocca"], "garnish": ["walnut", "sumac"]}})
        salad = next(l for l in (await self.ok(MEM, f"/orders/{oid}"))["lines"] if l["id"] == salad["id"])
        self.assertEqual((salad["price"], salad["bowl"]["builder"]), (round((1800 + 100) * 0.9), "salad"))
        await self.fails(MEM, f"/lines/{salad['id']}/bowl", {"options": self.BOWL}, "الأساس")
        # past dishes, each builder its own
        bowls = (await self.ok(MEM, f"/restaurants/{rid}/bowls"))["bowls"]
        salads = (await self.ok(MEM, f"/restaurants/{rid}/bowls?builder=salad"))["bowls"]
        self.assertEqual(([b["pay"] for b in bowls], [s["picks"]["garnish"] for s in salads]), ([3060], [["walnut", "sumac"]]))
        self.assertEqual((await self.ok(MEM, f"/restaurants/{rid}/bowls?builder=pizza"))["bowls"], [])
        # a builder that isn't there, and nothing but built dishes
        await self.fails(MEM, f"/orders/{oid}/lines", {"options": {**self.SALAD, "builder": "pizza"}}, "لم يعد")
        await self.fails(MEM, f"/orders/{oid}/lines", {"custom_name": "شي", "custom_price": "5"}, "السلطة")
        # the organizer builds a salad for someone who ate with us
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "options": {"builder": "salad", "base": ["kale"]}})
        line = self.line_of(await self.ok(ORG, f"/orders/{oid}"), OTHER)
        self.assertEqual((line["price"], line["bowl"]["text"]), (round(2300 * 0.9), ["الأساس: كيل", "الصلصات: بدون"]))

    async def test_a_bowl_saved_before_builders_had_ids_edits_as_a_bowl(self):
        rid = await self.bowl_restaurant(salad=True)
        oid = await self.order(rid)
        cfg = builder.of(db.get_restaurant(rid))
        old = json.loads(builder.snapshot(cfg, builder.clean(cfg, {"base": ["white"]})))
        del old["builder"], old["sections"]
        old["v"] = 1
        lid = db.add_line(oid, MEM, "اصنع البول بنفسك", "", old["pay"], 1, "", False, json.dumps(old, ensure_ascii=False))
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["bowl"]["builder"], line["bowl"]["text"]), ("bowl", ["الرز: رز أبيض", "الصوص: بدون"]))
        self.assertEqual(len((await self.ok(MEM, f"/restaurants/{rid}/bowls"))["bowls"]), 1)
        self.assertEqual((await self.ok(MEM, f"/restaurants/{rid}/bowls?builder=salad"))["bowls"], [])
        await self.ok(MEM, f"/lines/{lid}/bowl", {"options": {"base": ["brown"], "addon": ["corn"]}})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["price"], line["bowl"]["builder"], line["bowl"]["text"][0]), (1800, "bowl", "الرز: رز بني"))

    async def test_an_old_bowl_finds_the_bowl_even_under_another_id(self):
        rid = await self.restaurant()
        menus = Path(__file__).resolve().parent.parent / "menus"
        bowl = {**json.loads((menus / "example-bowl.json").read_text(encoding="utf-8")), "id": "house"}
        db.set_builder(rid, json.dumps([bowl, json.loads((menus / "example-salad.json").read_text(encoding="utf-8"))]))
        oid = await self.order(rid)
        cfg = builder.of(db.get_restaurant(rid))
        old = json.loads(builder.snapshot(cfg, builder.clean(cfg, {"base": ["white"]})))
        del old["builder"], old["sections"]
        lid = db.add_line(oid, MEM, "اصنع البول بنفسك", "", old["pay"], 1, "", False, json.dumps(old, ensure_ascii=False))
        # saved before builders had ids: the builder called "bowl", else the first one (which old apps show)
        self.assertEqual(self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)["bowl"]["builder"], "house")
        self.assertEqual(len((await self.ok(MEM, f"/restaurants/{rid}/bowls"))["bowls"]), 1)
        await self.ok(MEM, f"/lines/{lid}/bowl", {"options": {"base": ["brown"]}})
        self.assertEqual(self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)["bowl"]["builder"], "house")

    async def test_menu_sections_sizes_and_platforms(self):
        rid = await self.restaurant()
        r = await self.ok(ORG, f"/restaurants/{rid}")
        sizes = {i["name"]: [v["name"] for v in i["variants"]] for i in r["menu"]}
        self.assertEqual(sizes["بطاطس"], ["صغير", "كبير"])
        self.assertEqual({i["name"]: i["section"] for i in r["menu"]}["بيبسي"], "مشروبات")
        # "other" needs a typed name, which then shows instead of "أخرى"
        await self.fails(ORG, f"/restaurants/{rid}", {"platform": "other"}, "اسم التطبيق")
        await self.ok(ORG, f"/restaurants/{rid}", {"platform": "other", "platform_label": "مرسول"})
        r = await self.ok(ORG, f"/restaurants/{rid}")
        self.assertEqual(r["platform_name"], "مرسول")
        await self.fails(ORG, f"/restaurants/{rid}", {"platform": "uber"})
        await self.fails(ORG, f"/restaurants/{rid}", {"link": "http://x.com"}, "https")
        # several apps: the first one picked is the main one
        await self.ok(ORG, f"/restaurants/{rid}", {"platforms": ["locate", "keeta"]})
        r = await self.ok(ORG, f"/restaurants/{rid}")
        self.assertEqual(r["platform"], "locate")
        self.assertEqual([a["name"] for a in r["apps"]], ["لوكيت", "كيتا"])
        listed = next(x for x in (await self.ok(MEM, "/restaurants"))["restaurants"] if x["id"] == rid)
        self.assertEqual([a["key"] for a in listed["apps"]], ["locate", "keeta"])
        await self.fails(ORG, f"/restaurants/{rid}", {"platforms": ["keeta", "other"]}, "اسم التطبيق")
        await self.fails(ORG, f"/restaurants/{rid}", {"platforms": ["keeta", "uber"]})
        await self.ok(ORG, f"/restaurants/{rid}", {"platform": "keeta"})  # one app again
        self.assertEqual(len((await self.ok(ORG, f"/restaurants/{rid}"))["apps"]), 1)

    async def test_menu_photo_rejects_non_images(self):
        rid = await self.restaurant()
        await self.fails(ORG, f"/restaurants/{rid}/photo", {"image": "abc"}, "صورة")
        await self.fails(ORG, "/restaurants/999999/photo", {"image": base64.b64encode(b"x" * 2000).decode()})

    async def test_profile_photo_and_restaurant_pictures(self):
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        saved = (service.AVATARS, service.LOGOS, service.COVERS, service._avatars)
        service.AVATARS, service.LOGOS, service.COVERS, service._avatars = tmp / "avatars", tmp / "logos", tmp / "covers", None
        try:
            jpg = "data:image/jpeg;base64," + base64.b64encode(service.JPEG + b"x" * 500).decode()
            png = base64.b64encode(service.PNG + b"x" * 500).decode()
            await self.fails(MEM, "/profile/photo", {"image": png}, "صورة")  # a profile photo must be a JPEG
            photo = (await self.ok(MEM, "/profile/photo", {"image": jpg}))["photo"]
            self.assertTrue(photo.startswith(f"/api/avatar/{MEM}?v="))
            self.assertEqual((await self.ok(ORG, f"/users/{MEM}"))["user"]["photo"], photo)
            r = await self.client.get(photo, headers=self.cookie(ORG))
            self.assertEqual((r.status, r.content_type), (200, "image/jpeg"))
            self.assertEqual((await self.client.get(photo)).status, 401)  # only for signed-in people
            self.assertEqual((await self.ok(MEM, "/profile/photo", {"image": ""}))["photo"], "")
            self.assertEqual((await self.client.get(photo, headers=self.cookie(ORG))).status, 404)

            rid = await self.restaurant()
            await self.fails(OTHER, f"/restaurants/{rid}/image", {"kind": "logo", "image": jpg}, "صورة")
            await self.fails(OTHER, f"/restaurants/{rid}/image", {"kind": "../x", "image": png})
            d = await self.ok(OTHER, f"/restaurants/{rid}/image", {"kind": "logo", "image": png})
            self.assertIn(str(rid), d["logos"])
            d = await self.ok(OTHER, f"/restaurants/{rid}/image", {"kind": "cover", "image": jpg})
            self.assertIn(str(rid), d["covers"])
            d = await self.ok(OTHER, f"/restaurants/{rid}/image", {"kind": "logo", "image": ""})
            self.assertNotIn(str(rid), d["logos"])
        finally:
            service.AVATARS, service.LOGOS, service.COVERS, service._avatars = saved

    @unittest.skipUnless(sys.platform == "darwin", "menu photos are read with macOS Vision")
    async def test_menu_photo_parser(self):
        from foodbot import ocr
        boxes = [{"t": "المشروبات", "x": .6, "y": .05, "w": .3, "h": .06},
                 {"t": "بيبسي", "x": .7, "y": .15, "w": .2, "h": .04}, {"t": "3 SAR", "x": .05, "y": .15, "w": .1, "h": .04},
                 {"t": "عصير برتقال", "x": .6, "y": .25, "w": .3, "h": .04}, {"t": "١٢", "x": .05, "y": .25, "w": .05, "h": .04}]
        text, _ = ocr.to_lines(boxes)
        self.assertEqual(text.splitlines(), ["# المشروبات", "بيبسي 3", "عصير برتقال 12"])

    async def test_bill_photo_sets_prices_fees_and_total(self):
        from foodbot import ocr
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج"), "qty": 2})
        await self.ok(ORG, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بطاطس", "كبير")})
        await self.ok(ORG, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        for u in (MEM, ORG):
            await self.ok(u, f"/orders/{oid}/confirm", {})
        # the bill as read: the "2" of "2x" lost, an extra bread nobody ordered, free delivery, a discount
        rows = [("ملخص الطلب", None), ("x برجر دجاج", "33.00 ر.س"), ("حار", None), ("بطاطس مقلية كبير", "9.00 SAR"),
                ("بيبسي", "3.00 ر.س"), ("خبز إضافي", "2.00 ر.س"), ("المجموع الفرعي", "47.00 ر.س"), ("رسوم التوصيل", "مجاني"),
                ("رسوم الخدمة", "1.50 ر.س"), ("خصم العرض", "-5.00 ر.س"), ("الإجمالي (شامل الضريبة)", "43.50 ر.س")]
        boxes = []
        for n, (name, price) in enumerate(rows):
            boxes.append({"t": name, "x": .55, "y": .05 + n * .06, "w": .4, "h": .03})
            if price:
                boxes.append({"t": price, "x": .05, "y": .051 + n * .06, "w": .2, "h": .03})

        async def fake_read(data):
            return boxes
        saved = (ocr.read_image, service.RECEIPTS)
        ocr.read_image, service.RECEIPTS = fake_read, Path(tempfile.mkdtemp())
        photo = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 20).decode()
        try:
            await self.fails(ORG, f"/orders/{oid}/receipt", {"image": photo})  # still open: the bill comes after ordering
            await self.ok(ORG, f"/orders/{oid}/close", {})
            await self.fails(MEM, f"/orders/{oid}/receipt", {"image": photo})
            r = await self.ok(ORG, f"/orders/{oid}/receipt", {"image": photo})
            self.assertEqual((r["delivery"], r["service"], r["discount"], r["total"]), (0, 150, 500, 4350))
            sug = {g["item"] + g["variant"]: (g["suggest"], g["qty"]) for g in r["groups"]}
            self.assertEqual(sug, {"برجر دجاج": (1650, 2), "بطاطسكبير": (900, 1), "بيبسي": (300, 1)})
            used = {i for g in r["groups"] for i in g["match"]}
            self.assertEqual([it["name"] for it in r["items"] if it["i"] not in used], ["خبز إضافي"])
            self.assertTrue((await self.ok(MEM, f"/orders/{oid}"))["receipt"])
            got = await self.client.get((await self.ok(MEM, f"/orders/{oid}"))["receipt"], headers=self.cookie(MEM))
            self.assertEqual(got.status, 200)
            # the organizer applies the prices; the app spread the discount (and the extra bread) over the dishes
            prices = {l["id"]: p for g in r["groups"] for l in g["lines"]
                      for p in [{"برجر دجاج": "15.40", "بطاطس": "8.40", "بيبسي": "2.80"}[g["item"]]]}
            self.pushes.clear()
            await self.ok(ORG, f"/orders/{oid}/receipt/apply", {"prices": prices, "delivery": "0", "service": "1.50"})
            split = {s["user"]["id"]: s["total"] for s in (await self.ok(ORG, f"/orders/{oid}"))["split"]}
            self.assertEqual(sum(split.values()), 4350)
            self.assertEqual(split[MEM], 3080 + 75)
            self.assertTrue(any(MEM in uids for uids, *_ in self.pushes))
        finally:
            ocr.read_image, service.RECEIPTS = saved

    # ---------- orders: notes, organizer price fixes, bill ----------

    async def test_notes_and_organizer_price_edit(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج"), "qty": 2,
                                                     "note": "حار، زيادة جبن"})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["price"], line["note"]), (1500, "حار، زيادة جبن"))

        # the member edits their own note; nobody else can
        await self.ok(MEM, f"/lines/{line['id']}", {"note": "حار، زيادة جبن، بدون بصل"})
        await self.fails(OTHER, f"/lines/{line['id']}", {"note": "x"})
        # only the organizer fixes prices, even while the order is still open
        await self.fails(MEM, f"/bill-lines/{line['id']}", {"price": "1"}, "للمنظم")
        self.pushes.clear()
        await self.ok(ORG, f"/bill-lines/{line['id']}", {"price": "17", "note": "حار، زيادة جبن +2"})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        self.assertEqual((line["price"], line["qty"], line["note"]), (1700, 2, "حار، زيادة جبن +2"))
        self.assertEqual(self.pushes[-1][0], [MEM])  # the member is told
        self.assertIn("17", self.pushes[-1][2])
        # "not available" is only for the bill review
        await self.fails(ORG, f"/bill-lines/{line['id']}", {"toggle": True})

        # close, approve: the share uses the fixed price plus half the delivery
        await self.ok(OTHER, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي"), "qty": 1})
        for u in (MEM, OTHER):
            await self.ok(u, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/finalize", {})
        od = await self.ok(MEM, f"/orders/{oid}")
        share = {s["user"]["id"]: s["total"] for s in od["shares"]}
        self.assertEqual(share[MEM], 3400 + 300)
        self.assertEqual(share[OTHER], 300 + 300)
        await self.fails(ORG, f"/bill-lines/{line['id']}", {"price": "1"})

    async def test_only_confirmed_orders_count(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.fails(MEM, f"/orders/{oid}/confirm", {}, "فاضية")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج")})
        await self.ok(OTHER, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["confirmed"], [])
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["confirmed"], [MEM])
        # any change to my order needs a new confirmation
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)
        await self.ok(MEM, f"/lines/{line['id']}", {"qty": 2})
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["confirmed"], [])
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        # closing drops whoever did not confirm, and tells them
        self.pushes.clear()
        await self.ok(ORG, f"/orders/{oid}/close", {})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual({l["user"]["id"] for l in od["lines"]}, {MEM})
        self.assertTrue(any(p[0] == [OTHER] and "ما انحسب" in p[1] for p in self.pushes))
        await self.fails(MEM, f"/orders/{oid}/confirm", {})

    async def test_shared_bill_needs_confirmation_too(self):
        rid = await self.restaurant("دجاج شواية 0\nدجاج فحم 0")
        await self.ok(ORG, f"/restaurants/{rid}", {"shared": True})
        oid = await self.order(rid)
        menu = (await self.ok(MEM, f"/orders/{oid}"))["menu"]
        for u in (MEM, OTHER):
            await self.ok(u, f"/orders/{oid}/pick", {"item_id": menu[0]["id"]})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual({l["user"]["id"] for l in od["lines"]}, {MEM})

    async def test_organizer_extends_the_time(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج")})
        await self.ok(OTHER, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.fails(MEM, f"/orders/{oid}/extend", {"minutes": 10})
        await self.fails(ORG, f"/orders/{oid}/extend", {"minutes": 0})
        await self.fails(ORG, f"/orders/{oid}/extend", {"minutes": 500})
        self.pushes.clear()
        self.bot.sent.clear()
        before = db.get_order(oid)
        await self.ok(ORG, f"/orders/{oid}/extend", {"minutes": 10})
        after = db.get_order(oid)
        self.assertEqual(after["add_cutoff"], before["add_cutoff"] + 600)
        self.assertEqual(after["close_at"], before["close_at"] + 600)
        self.assertEqual(after["reminded"], 0)  # the "few minutes left" reminder fires again before the new time
        # everyone hears about it (not the organizer), and whoever has not confirmed gets their own nudge
        self.assertTrue(any(p[0] is None and "تمدد" in p[1] and p[2] for p in self.pushes))
        self.assertFalse(any(p[0] and ORG in p[0] for p in self.pushes))
        self.assertTrue(any(p[0] == [OTHER] and "ما أكدت" in p[1] for p in self.pushes))
        self.assertFalse(any(p[0] and MEM in p[0] and "ما أكدت" in p[1] for p in self.pushes))
        self.assertEqual(self.bot.sent, [])  # the group only hears about new orders and votes
        # a short extension right at the end does not repeat the reminder (the extension message says it)
        db.conn().execute("UPDATE orders SET add_cutoff=?, reminded=1 WHERE id=?", (db.now() + 30, oid))
        db.conn().commit()
        await self.ok(ORG, f"/orders/{oid}/extend", {"minutes": 1})
        self.assertEqual(db.get_order(oid)["reminded"], 1)

    async def test_extend_reopens_a_locked_order_until_ordered(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        db.conn().execute("UPDATE orders SET add_cutoff=?, close_at=? WHERE id=?", (db.now() - 5, db.now() + 900, oid))
        db.conn().commit()
        await service.tick()
        self.assertEqual(db.get_order(oid)["status"], "locked")
        self.pushes.clear()
        await self.ok(ORG, f"/orders/{oid}/extend", {"minutes": 15})
        o = db.get_order(oid)
        self.assertEqual(o["status"], "open")
        self.assertAlmostEqual(o["add_cutoff"], db.now() + 900, delta=3)
        self.assertGreaterEqual(o["close_at"], o["add_cutoff"])
        self.assertTrue(any("رجعت الإضافة" in p[1] for p in self.pushes))
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/ordered", {"minutes": 30})
        await self.fails(ORG, f"/orders/{oid}/extend", {"minutes": 10})

    async def test_last_call_two_minutes_before_adding_closes(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(OTHER, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        db.conn().execute("UPDATE orders SET add_cutoff=?, reminded=1 WHERE id=?", (db.now() + 100, oid))
        db.conn().commit()
        self.pushes.clear()
        await service.tick()
        self.assertTrue(any(p[0] is None and "آخر فرصة" in p[1] and "1 من 2 أكدوا" in p[2] for p in self.pushes))
        self.assertTrue(any(p[0] == [OTHER] and "ما أكدت" in p[1] for p in self.pushes))
        self.pushes.clear()
        await service.tick()  # only once
        self.assertEqual(self.pushes, [])
        # extending gives a new last call before the new time
        await self.ok(ORG, f"/orders/{oid}/extend", {"minutes": 10})
        self.assertEqual(db.get_order(oid)["last_call"], 0)

    async def test_food_almost_here(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/ordered", {"minutes": 30})
        self.pushes.clear()
        await service.tick()
        self.assertFalse(any("قرّب يوصل" in p[1] for p in self.pushes))  # not yet
        db.conn().execute("UPDATE orders SET ordered_at=?, eta_at=? WHERE id=?", (db.now() - 1500, db.now() + 240, oid))
        db.conn().commit()
        await service.tick()
        await service.tick()
        near = [p for p in self.pushes if "قرّب يوصل" in p[1]]
        self.assertEqual(len(near), 1)
        self.assertEqual(set(near[0][0]), {MEM})
        # a new arrival time can tell them again
        await self.ok(ORG, f"/orders/{oid}/ordered", {"minutes": 20})
        self.assertEqual(db.get_order(oid)["near_sent"], 0)

    def test_notifications_about_one_order_replace_each_other(self):
        self.assertEqual(push.tag_of("/#/order/12"), "order-12")
        self.assertEqual(push.tag_of("/#/vote"), "vote")
        self.assertIsNone(push.tag_of("/#/money"))

    async def test_organizer_reminds_people_who_did_not_confirm(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.fails(ORG, f"/orders/{oid}/nudge", {}, "الكل أكد")
        await self.ok(OTHER, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.fails(MEM, f"/orders/{oid}/nudge", {})
        self.pushes.clear()
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}/nudge", {}))["sent"], 1)
        self.assertEqual([p[0] for p in self.pushes], [[OTHER]])
        await self.fails(ORG, f"/orders/{oid}/nudge", {}, "انتظر")

    async def test_admin_sees_the_app_as_a_teammate_read_only(self):
        config.ADMIN_IDS = {ORG}
        try:
            await self.fails(MEM, "/admin/view", {"uid": OTHER}, "للأدمن")
            r = await self.client.post("/api/admin/view", json={"uid": MEM}, headers=self.cookie(ORG))
            self.assertIn("fs_view=", r.headers.get("Set-Cookie", ""))
            self.client.session.cookie_jar.clear()  # cookies are passed by hand below
            viewing = {"Cookie": f"fs=tok{ORG}{id(self)}; fs_view={MEM}"}
            db.conn().execute("UPDATE users SET last_seen=1 WHERE id=?", (MEM,))
            db.conn().commit()
            me = (await (await self.client.get("/api/me", headers=viewing)).json())["data"]
            self.assertEqual(me["user"]["id"], MEM)
            self.assertEqual(me["admin"], {"id": ORG, "viewing": MEM})
            self.assertEqual(db.get_user(MEM)["last_seen"], 1)  # looking doesn't make them "online"
            # nothing can be changed in their name
            rid = await self.restaurant()
            oid = await self.order(rid)
            od = await self.ok(MEM, f"/orders/{oid}")
            r = await self.client.post(f"/api/orders/{oid}/lines", json={"variant_id": self.variant(od, "بيبسي")},
                                       headers=viewing)
            self.assertEqual(r.status, 403)
            self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["lines"], [])
            # back to their own account
            r = await self.client.post("/api/admin/view", json={"uid": 0}, headers=viewing)
            self.assertTrue((await r.json())["ok"])
            # a non-admin's view cookie is ignored
            me = (await (await self.client.get("/api/me", headers={"Cookie": f"fs=tok{MEM}{id(self)}; fs_view={OTHER}"})).json())["data"]
            self.assertEqual(me["user"]["id"], MEM)
            self.assertIsNone(me["admin"])
        finally:
            config.ADMIN_IDS = set()

    def telegram_init(self, user, token="123:FAKE", age=0, **extra):
        import hashlib, hmac, json, urllib.parse
        fields = {"auth_date": str(db.now() - age), "user": json.dumps(user), **extra}
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return urllib.parse.urlencode(fields)

    async def test_opened_from_telegram_signs_in_directly(self):
        saved = config.BOT_TOKEN
        config.BOT_TOKEN = "123:FAKE"
        try:
            new = 9177
            self.bot.members.add(new)
            ok = self.telegram_init({"id": new, "first_name": "Nada", "last_name": "New", "username": "nada"},
                                    start_param="order_6")
            r = await self.client.post("/api/login/telegram", json={"init_data": ok})
            self.assertTrue((await r.json())["ok"])
            token = r.cookies["fs"].value
            me = (await (await self.client.get("/api/me", headers={"Cookie": f"fs={token}"})).json())["data"]
            self.assertEqual((me["user"]["id"], me["user"]["name"]), (new, "Nada New"))
            # forged, tampered, other bot's or stale data is refused
            for bad in (ok.replace("Nada", "Hack"), self.telegram_init({"id": new}, token="999:OTHER"),
                        self.telegram_init({"id": new}, age=2 * 86400), "", "user=%7B%22id%22%3A1%7D&hash=abc"):
                self.client.session.cookie_jar.clear()
                r = await self.client.post("/api/login/telegram", json={"init_data": bad})
                self.assertEqual(r.status, 401, bad[:40])
            # only members of the orders group get in
            outsider = self.telegram_init({"id": 9178, "first_name": "Out"})
            self.assertIn("أعضاء", (await (await self.client.post("/api/login/telegram",
                                                                    json={"init_data": outsider})).json())["error"])
        finally:
            config.BOT_TOKEN = saved

    async def test_custom_item_saved_to_menu(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        await self.ok(MEM, f"/orders/{oid}/lines", {"custom_name": "صوص خاص", "custom_price": "2", "save": True})
        await self.ok(MEM, f"/orders/{oid}/lines", {"custom_name": "شي سري", "custom_price": "5"})
        names = [i["name"] for i in (await self.ok(ORG, f"/restaurants/{rid}"))["menu"]]
        self.assertIn("صوص خاص", names)
        self.assertNotIn("شي سري", names)

    async def test_delivery_tracking(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.fails(ORG, f"/orders/{oid}/ordered", {"minutes": 30}, "أغلق")
        await self.fails(ORG, f"/orders/{oid}/arrived", {}, "أغلق")
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.fails(ORG, f"/orders/{oid}/ordered", {"minutes": 1})
        await self.fails(MEM, f"/orders/{oid}/ordered", {"minutes": 30})
        await self.ok(ORG, f"/orders/{oid}/ordered", {"minutes": 30})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertTrue(od["eta_at"] > od["ordered_at"])
        await self.ok(ORG, f"/orders/{oid}/arrived", {})
        self.assertTrue((await self.ok(MEM, f"/orders/{oid}"))["arrived_at"])
        # the loud alarm is only for the food arriving; every other notification is a soft chime
        loud = [t for t, snd in self.sounds if snd == "alarm"]
        self.assertEqual(len(loud), 1)
        self.assertIn("وصل الأكل", loud[0])
        self.assertTrue(any(snd == "chime" for _, snd in self.sounds))

    async def test_food_arrives_without_a_time_and_the_bar_follows_it(self):
        self.assertIsNone(await self.ok(MEM, "/latest"))
        rid = await self.restaurant()
        oid = await self.order(rid)
        self.assertEqual((await self.ok(MEM, "/latest"))["status"], "open")
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بيبسي")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        self.assertTrue((await self.ok(MEM, "/latest"))["joined"])
        await self.ok(ORG, f"/orders/{oid}/close", {})
        # the organizer never set an arrival time: the food can still be marked as here
        await self.fails(MEM, f"/orders/{oid}/arrived", {})
        await self.ok(ORG, f"/orders/{oid}/arrived", {})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertTrue(od["arrived_at"] and od["ordered_at"])
        await self.fails(ORG, f"/orders/{oid}/arrived", {}, "وصل")
        latest = await self.ok(MEM, "/latest")
        self.assertEqual((latest["id"], bool(latest["arrived_at"])), (oid, True))

    async def test_new_order_tells_the_group_once(self):
        rid = await self.restaurant()
        await self.order(rid)
        self.assertEqual(len(self.bot.sent), 1)
        chat_id, text, markup = self.bot.sent[0]
        self.assertIn("بدأنا طلب جديد", text)
        oid = max(o["id"] for o in db.conn().execute("SELECT id FROM orders"))
        self.assertEqual(markup.inline_keyboard[0][0].url, f"{config.APP_URL}/#/order/{oid}")
        config.GROUP_ANNOUNCE = False
        await self.order(await self.restaurant())
        self.assertEqual(len(self.bot.sent), 1)

    async def test_group_button_opens_the_mini_app_once_it_is_set_up(self):
        if not config.APP_URL.startswith("https://"):
            self.skipTest("Mini Apps need https")
        self.bot.mini_app = True
        hub._main_app["at"] = 0
        try:
            oid = await self.order(await self.restaurant())
            text, markup = self.bot.sent[-1][1:]
            self.assertEqual(markup.inline_keyboard[0][0].url, f"https://t.me/test_orders_bot?startapp=order_{oid}")
            self.assertIn("يفتح لك على طول", text)
            # the sign-in page offers it too, for old buttons and links opened in a browser
            r = await (await self.client.post("/api/login/start", json={})).json()
            # never the bare address: a phone may have saved another site's page there
            self.assertEqual(r["data"]["mini"], "https://t.me/test_orders_bot?startapp=home")
        finally:
            hub._main_app.update(at=0, on=False)

    # ---------- sharing a dish ----------

    async def test_share_a_dish_split_after_they_accept(self):
        rid = await self.restaurant()
        oid = await self.order(rid, delivery="6")
        od = await self.ok(MEM, f"/orders/{oid}")
        # MEM orders 2 burgers (30) and asks OTHER to share them
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج"), "qty": 2,
                                                    "partners": [OTHER, MEM]})
        self.assertEqual(self.pushes[-1][0], [OTHER])
        self.assertIn("يتقاسم", self.pushes[-1][1])
        line = next(l for l in (await self.ok(OTHER, f"/orders/{oid}"))["lines"] if l["user"]["id"] == MEM)
        self.assertEqual([(w["user"]["id"], w["status"]) for w in line["with"]], [(OTHER, "pending")])
        self.assertEqual(line["parts"], {str(MEM): 3000})  # nothing split until they say yes
        await self.fails(ORG, f"/lines/{line['id']}/answer", {"accept": True}, "غير موجودة")
        await self.fails(MEM, f"/lines/{line['id']}/partners", {"user_id": OTHER}, "مسبقاً")
        await self.ok(OTHER, f"/lines/{line['id']}/answer", {"accept": True})
        self.assertEqual(self.pushes[-1][0], [MEM])
        od = await self.ok(OTHER, f"/orders/{oid}")
        line = next(l for l in od["lines"] if l["id"] == line["id"])
        self.assertEqual(line["parts"], {str(MEM): 1500, str(OTHER): 1500})
        self.assertIn(OTHER, od["confirmed"])  # saying yes is OTHER's confirmation
        self.assertTrue(od["joined"])
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        split = {s["user"]["id"]: s for s in (await self.ok(ORG, f"/orders/{oid}"))["split"]}
        self.assertEqual((split[MEM]["items"], split[OTHER]["items"]), (1500, 1500))
        self.assertEqual(split[MEM]["delivery"] + split[OTHER]["delivery"], 600)  # both eat, both share delivery
        # the organizer changes the price: it is split again
        await self.ok(ORG, f"/bill-lines/{line['id']}", {"price": "20"})
        self.assertEqual(self.pushes[-1][0], [OTHER])
        split = {s["user"]["id"]: s for s in (await self.ok(ORG, f"/orders/{oid}"))["split"]}
        self.assertEqual((split[MEM]["items"], split[OTHER]["items"]), (2000, 2000))
        await self.ok(ORG, f"/orders/{oid}/finalize", {})
        past = (await self.ok(OTHER, "/past"))["orders"][0]
        self.assertEqual(past["me"]["items"][0]["price"], 2000)
        self.assertEqual(past["me"]["items"][0]["with"][0]["id"], MEM)

    async def test_share_declined_or_left_or_unanswered(self):
        rid = await self.restaurant()
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج")})
        lid = next(l["id"] for l in (await self.ok(MEM, f"/orders/{oid}"))["lines"] if l["user"]["id"] == MEM)
        await self.fails(OTHER, f"/lines/{lid}/partners", {"user_id": ORG})  # only the owner invites
        await self.fails(MEM, f"/lines/{lid}/partners", {"user_id": 424242}, "الفريق")
        await self.ok(MEM, f"/lines/{lid}/partners", {"user_id": OTHER})
        await self.ok(OTHER, f"/lines/{lid}/answer", {"accept": False})
        self.assertIn("اعتذر", self.pushes[-1][1])
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["lines"][-1]["with"], [])
        # accepted, then steps out: no longer counted or confirmed
        await self.ok(MEM, f"/lines/{lid}/partners", {"user_id": OTHER})
        await self.ok(OTHER, f"/lines/{lid}/answer", {"accept": True})
        await self.ok(OTHER, f"/lines/{lid}/unshare", {"user_id": OTHER})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertNotIn(OTHER, od["confirmed"])
        self.assertEqual(od["lines"][-1]["parts"], {str(MEM): 1500})
        # never answered: dropped when adding closes, the owner pays the whole dish
        await self.ok(MEM, f"/lines/{lid}/partners", {"user_id": ORG})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual(od["lines"][-1]["with"], [])
        self.assertIn("انتهت", [p[1] for p in self.pushes if p[0] == [MEM]][-1])

    async def test_no_sharing_in_headcount_orders(self):
        rid = await self.restaurant("دجاج شواية 10")
        await self.ok(ORG, f"/restaurants/{rid}", {"shared": True})
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/pick", {"item_id": od["menu"][0]["id"]})
        lid = (await self.ok(MEM, f"/orders/{oid}"))["lines"][0]["id"]
        await self.fails(MEM, f"/lines/{lid}/partners", {"user_id": OTHER}, "الفاتورة المشتركة")

    async def test_organizer_counts_in_someone_who_ate_with_us(self):
        rid = await self.restaurant()
        oid = await self.order(rid, delivery="9")
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج"), "qty": 2})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.fails(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "variant_id": 1}, "الفاتورة")  # adding is still open
        await self.ok(ORG, f"/orders/{oid}/close", {})
        od = await self.ok(ORG, f"/orders/{oid}")
        line = self.line_of(od, MEM)
        await self.fails(MEM, f"/orders/{oid}/eaters", {"user_id": OTHER, "share_line": line["id"]}, "للمنظم")
        await self.fails(ORG, f"/orders/{oid}/eaters", {"user_id": 424242, "share_line": line["id"]}, "الفريق")
        # OTHER wasn't in the order but ate half of MEM's burgers, and ORG had fries: both counted, fees split three ways
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "share_line": line["id"]})
        self.assertEqual(self.pushes[-1][0], [OTHER])
        self.assertIn("حسبك", self.pushes[-1][1])
        self.assertIn("مع Mona Member", self.pushes[-1][2])
        await self.fails(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "share_line": line["id"]}, "مسبقاً")
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": ORG, "variant_id": self.variant(od, "بطاطس", "كبير")})
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "custom_name": "شاي", "custom_price": "2", "qty": 2})
        split = {s["user"]["id"]: s for s in (await self.ok(ORG, f"/orders/{oid}"))["split"]}
        self.assertEqual({u: s["items"] for u, s in split.items()}, {MEM: 1500, OTHER: 1500 + 400, ORG: 800})
        self.assertEqual([split[u]["delivery"] for u in (MEM, OTHER, ORG)], [300, 300, 300])
        # a mistake: the organizer takes OTHER off the burgers again
        await self.ok(ORG, f"/lines/{line['id']}/unshare", {"user_id": OTHER})
        self.assertIn("شالك", self.pushes[-1][1])
        await self.ok(ORG, f"/orders/{oid}/finalize", {})
        shares = {s["user"]["id"]: s["items"] for s in (await self.ok(ORG, f"/orders/{oid}"))["shares"]}
        self.assertEqual(shares, {MEM: 3000, OTHER: 400, ORG: 800})

    async def test_counting_someone_in_a_headcount_order(self):
        rid = await self.restaurant("دجاج شواية 10")
        await self.ok(ORG, f"/restaurants/{rid}", {"shared": True})
        oid = await self.order(rid, delivery="0")
        od = await self.ok(MEM, f"/orders/{oid}")
        item = od["menu"][0]["id"]
        await self.ok(MEM, f"/orders/{oid}/pick", {"item_id": item})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.fails(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER}, "الصنف")
        await self.ok(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "item_id": item})
        await self.fails(ORG, f"/orders/{oid}/eaters", {"user_id": OTHER, "item_id": item}, "محسوب")
        await self.ok(ORG, f"/orders/{oid}/fees", {"total": "60"})
        split = {s["user"]["id"]: s["total"] for s in (await self.ok(ORG, f"/orders/{oid}"))["split"]}
        self.assertEqual(split, {MEM: 3000, OTHER: 3000})

    # ---------- money: payment methods, transfers, reminders ----------

    async def owed_order(self):
        """MEM owes ORG for one finalized order; returns the amount in halalas."""
        rid = await self.restaurant()
        oid = await self.order(rid, delivery="0")
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "برجر دجاج")})
        await self.ok(MEM, f"/orders/{oid}/confirm", {})
        await self.ok(ORG, f"/orders/{oid}/close", {})
        await self.ok(ORG, f"/orders/{oid}/finalize", {})
        owe = next(x for x in (await self.ok(MEM, "/money"))["owe"] if x["user"]["id"] == ORG)
        return owe["payable"]

    async def test_payment_methods(self):
        await self.fails(ORG, "/pay-methods", {"kind": "alrajhi", "iban": "SA12"}, "SA")
        await self.fails(ORG, "/pay-methods", {"kind": "other", "account": "1"}, "اسم")
        await self.ok(ORG, "/pay-methods", {"kind": "sab", "account": "123456"})
        await self.ok(ORG, "/pay-methods", {"kind": "other", "label": "بنك الجزيرة", "account": "99"})
        labels = [m["label"] for m in (await self.ok(MEM, f"/users/{ORG}"))["methods"]]
        self.assertIn("ساب", labels)
        self.assertIn("بنك الجزيرة", labels)

    async def test_transfer_needs_a_method_and_shows_it(self):
        due = await self.owed_order()
        self.assertGreater(due, 0)
        mid = await self.ok(ORG, "/pay-methods", {"kind": "stcbank", "account": "0501234567"})
        half = f"{due // 2 / 100:.2f}"
        await self.fails(MEM, "/pay", {"to": ORG, "amount": half}, "طريق")
        await self.fails(MEM, "/pay", {"to": ORG, "amount": half, "method": "m:999999"})
        await self.fails(MEM, "/pay", {"to": ORG, "amount": "9999", "method": "cash"}, "أكبر")
        await self.ok(MEM, "/pay", {"to": ORG, "amount": half, "method": f"m:{mid['id']}"})
        pending = [p for p in (await self.ok(ORG, "/money"))["pending"] if p["payer"]["id"] == MEM]
        self.assertEqual(pending[-1]["method"], "STC Bank (4567)")
        self.assertIn("STC Bank", self.pushes[-1][2])
        await self.ok(ORG, f"/payments/{pending[-1]['id']}", {"action": "ok"})
        left = next(x for x in (await self.ok(MEM, "/money"))["owe"] if x["user"]["id"] == ORG)["amount"]
        self.assertEqual(left, due - due // 2)

    async def test_past_orders_show_what_is_paid(self):
        due = await self.owed_order()
        past = await self.ok(MEM, "/past")
        mine = past["orders"][0]
        self.assertEqual(mine["me"]["unpaid"], mine["me"]["share"])  # the newest order is the unpaid one
        self.assertTrue(mine["me"]["items"])
        self.assertEqual(past["summary"]["owe"], due)
        org = (await self.ok(ORG, "/past"))["orders"][0]
        self.assertEqual(org["collect"]["unpaid"], mine["me"]["share"])
        self.assertEqual(org["collect"]["people"][0]["user"]["id"], MEM)
        await self.ok(MEM, "/pay", {"to": ORG, "amount": f"{due / 100:.2f}", "method": "cash"})
        pid = (await self.ok(ORG, "/money"))["pending"][-1]["id"]
        await self.ok(ORG, f"/payments/{pid}", {"action": "ok"})
        past = await self.ok(MEM, "/past")
        self.assertEqual(past["orders"][0]["me"]["unpaid"], 0)
        self.assertEqual(past["summary"]["owe"], 0)
        self.assertEqual((await self.ok(ORG, "/past"))["orders"][0]["collect"]["unpaid"], 0)

    async def test_remind_once_every_few_hours(self):
        await self.owed_order()
        await self.fails(MEM, "/remind", {"to": ORG}, "ما عليه")
        self.bot.sent.clear()
        await self.ok(ORG, "/remind", {"to": MEM})
        self.assertEqual(self.pushes[-1][0], [MEM])
        self.assertEqual(self.bot.sent[-1][0], MEM)  # private Telegram message
        await self.fails(ORG, "/remind", {"to": MEM}, "ذكّرته")
        due = next(x for x in (await self.ok(ORG, "/money"))["due"] if x["user"]["id"] == MEM)
        self.assertTrue(due["reminded_at"])

    # ---------- people, favorites, leaderboard ----------

    async def test_profile_favorites_and_team(self):
        await self.ok(MEM, "/profile", {"title": "مصممة", "bio": "أحب البرجر"})
        p = await self.ok(ORG, f"/users/{MEM}")
        self.assertEqual((p["user"]["title"], p["me"]), ("مصممة", False))
        rid = await self.restaurant()
        self.assertTrue((await self.ok(MEM, "/favorites", {"kind": "r", "id": rid}))["on"])
        self.assertIn(rid, (await self.ok(MEM, "/restaurants"))["favs"]["r"])
        self.assertFalse((await self.ok(MEM, "/favorites", {"kind": "r", "id": rid}))["on"])
        await self.fails(MEM, "/favorites", {"kind": "x", "id": 1})
        team = await self.ok(MEM, "/team")
        self.assertTrue({ORG, MEM} <= {t["id"] for t in team})

    async def test_month_leaderboard(self):
        await self.owed_order()
        m = await self.ok(ORG, "/month")
        keys = {a["key"]: a for a in m["awards"]}
        self.assertIn(ORG, [u["id"] for u in keys["organizer"]["users"]])
        self.assertTrue(m["top_item"])
        home = await self.ok(ORG, "/home")
        self.assertLessEqual(len(home["board"]), 3)
        self.assertTrue(home["board"])

    async def test_test_mode_sends_everything_to_the_tester(self):
        config.TEST_MODE, config.TEST_USER = True, ORG
        sent = []
        real_send = push.send
        push.send = self._saved[0]  # the real sender, which applies the test-mode redirect
        db.add_push_sub(ORG, "https://push.example/org", "k", "a")
        db.add_push_sub(MEM, "https://push.example/mem", "k", "a")
        try:
            from unittest import mock
            with mock.patch.object(push, "_send_one", lambda sub, payload, ttl=3600: sent.append((sub["user_id"], payload)) or True):
                await push.send([MEM], "تذكير", "body")
                await push.send(None, "طلب جديد", "body")
                await push.send([ORG], "لي أنا", "body", exclude=(ORG,))
            self.assertEqual([u for u, _ in sent], [ORG, ORG])  # never MEM, nothing for an excluded-only send
            self.assertIn("→ Mona Member", sent[0][1])
            self.assertIn("→ الكل", sent[1][1])
            # Telegram: group announcements and private reminders come to the tester, labelled
            self.bot.sent.clear()
            await hub.direct(MEM, "عليك فلوس")
            await hub.announce(-100777, "بدأنا طلب")
            self.assertEqual([c for c, _, _ in self.bot.sent], [ORG, ORG])
            self.assertIn("→ Mona Member", self.bot.sent[0][1])
            self.assertIn("رسالة الجروب", self.bot.sent[1][1])
            # only the tester can use the app, and can act as a teammate
            r = await self.client.get("/api/me", headers=self.cookie(MEM))
            self.assertEqual(r.status, 503)
            me = await self.ok(ORG, "/me")
            self.assertEqual(me["test"], {"tester": ORG})
            r = await self.client.post("/api/test/as", json={"uid": MEM}, headers=self.cookie(ORG))
            acting = r.cookies["fs_as"].value
            r = await self.client.get("/api/me", headers={"Cookie": f"fs=tok{ORG}{id(self)}; fs_as={acting}"})
            self.assertEqual((await r.json())["data"]["user"]["id"], MEM)
        finally:
            push.send = real_send
            config.TEST_MODE, config.TEST_USER = False, None
            db.conn().execute("DELETE FROM push_subs WHERE endpoint LIKE 'https://push.example/%'")
            db.conn().commit()

    async def test_arabic_counting(self):
        self.assertEqual(service.count(1, "طلب واحد", "طلبين", "طلبات"), "طلب واحد")
        self.assertEqual(service.count(2, "طلب واحد", "طلبين", "طلبات"), "طلبين")
        self.assertEqual(service.count(5, "طلب واحد", "طلبين", "طلبات"), "5 طلبات")
        self.assertEqual(service.count(12, "طلب واحد", "طلبين", "طلبات", "طلب"), "12 طلب")

    # ---------- offers ----------

    def fixture(self, channel):
        with open(os.path.join(os.path.dirname(__file__), "fixtures", f"{channel}.html"), encoding="utf-8") as f:
            return f.read()

    async def offers_from_fixtures(self):
        """The three made-up channel pages in tests/fixtures (the shape of t.me/s/<channel>), read at midnight
        Riyadh time on 2 Nov 2026."""
        from datetime import datetime, timezone
        from foodbot import offers
        c = db.conn()
        for t in ("offers", "offer_channels", "offer_reports"):
            c.execute(f"DELETE FROM {t}")
        c.commit()
        if not db.find_restaurant("بيتزا النخلة"):
            await self.ok(ORG, "/restaurants", {"name": "بيتزا النخلة"})
        saved = db.now
        at = int(datetime(2026, 11, 2, 21, 0, tzinfo=timezone.utc).timestamp())
        db.now = lambda: at
        self.addCleanup(lambda: setattr(db, "now", saved))
        offers.ensure_channels()
        found = {ch["name"]: await offers.read_channel(ch, self.fixture(ch["name"])) for ch in db.offer_channels()}
        db.expire_offers()
        return found

    def test_offer_text_is_understood(self):
        from foodbot import offers
        rests = [{"id": 1, "name": "بيتزا النخلة"}, {"id": 2, "name": "البقالة"}]
        o = offers.parse_offer("بيتزا النخلة 🍕\n\n🔸️‏خصم 50% على كامل المنيو\n\n🎟‏الكود: PALM50", rests=rests)
        self.assertEqual((o["name"], o["headline"], o["pct"], o["code"], o["restaurant_id"]),
                         ("بيتزا النخلة", "خصم 50%", 50, "PALM50", 1))
        o = offers.parse_offer("🟩 تطبيق جاهز\n\n✔️ خصم 30% على المطاعم في البنر\n\n🔴 لمدة ساعة واحدة فقط\n\n"
                               "✔️ حد أقصى للخصم 34 ريال", rests=rests)
        self.assertEqual((o["name"], o["pct"], o["max_off"], o["apps"]), ("جاهز", 30, 3400, "jahez"))
        self.assertEqual(offers.expiry_of(o["text"], 1000), 1000 + 3600)
        # not food: Amazon, a pharmacy, shoes; "البقالة" is a common word, not our restaurant
        for text in ("🟩 كود خصم أمازون 10% بحد 50 ريال خاص بمتابعي القناة",
                     "وصل الرصيد المجاني من صيدلية الحي ✅ رصيد 50 ريال مجانًا", "احذيه منزليه تبدا بـ21 ريال كود: ACS20",
                     "تطبيق جايك رصيد 10 ريال تطلب فيه من البقاله\nاكتب في البحث تموينات"):
            self.assertIsNone(offers.parse_offer(text, rests=rests), text)

    async def test_offers_read_from_channels_kept_once(self):
        from foodbot import offers
        found = await self.offers_from_fixtures()
        self.assertGreater(found["restoffers"], 5)
        data = await self.ok(MEM, "/offers")
        names = [o["name"] for o in data["active"]]
        palm = next(o for o in data["active"] if "PALM50" in o["codes"])
        # posted in two channels, kept once, first because it is one of our restaurants
        self.assertEqual(data["active"][0]["id"], palm["id"])
        sources = json.loads(offers.db.get_offer(palm["id"])["sources"])
        self.assertEqual(sorted(s["channel"] for s in sources), ["restoffers", "saudioffers0"])
        # nothing in the app points back to Telegram
        self.assertFalse({"sources", "photo"} & palm.keys())
        self.assertEqual(offers.shown_text("خصم 50%\nتابعونا على قناة التليجرام\nt.me/restoffers\nالكود: X"), "خصم 50%\nالكود: X")
        self.assertEqual(palm["pct"], 50)
        self.assertTrue(palm["restaurant_id"])
        # one post with four codes of one app is four offers
        self.assertEqual(sorted(o["codes"][0] for o in data["active"] if o["name"] == "ذا شفز"),
                         ["CHEF100", "CHEF15", "CHEF20", "CHEF25"])
        self.assertFalse(any("أمازون" in n or "صيدلية" in n for n in names))
        # the one-hour Jahez offer is over by now, so it isn't shown
        self.assertNotIn("جاهز", names)
        # no notifications about offers, and reading again finds nothing new
        self.assertFalse([p for p in self.pushes if "عرض" in p[1]])
        for ch in db.offer_channels():
            self.assertEqual(await offers.read_channel(ch, self.fixture(ch["name"])), 0)
        # the restaurant card and the order page show it
        rs = (await self.ok(MEM, "/restaurants"))["restaurants"]
        self.assertEqual(next(r for r in rs if r["name"] == "بيتزا النخلة")["offer"]["codes"], ["PALM50"])
        oid = await self.order(palm["restaurant_id"])
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["offer"]["id"], palm["id"])

    async def test_new_offers_kept_once_and_can_be_reported(self):
        from foodbot import offers
        await self.offers_from_fixtures()
        ch = dict(db.get_offer_channel("restoffers"))
        page = self.fixture("restoffers").replace('data-post="restoffers/8968"', 'data-post="restoffers/9999"')
        self.assertEqual(await offers.read_channel(ch, page), 0)  # the same pizza offer again: one more source
        ch = dict(db.get_offer_channel("restoffers"))
        page = page.replace("PALM50", "PALM60").replace("خصم 50%", "خصم 60%").replace("9999", "10000")
        self.assertEqual(await offers.read_channel(ch, page), 1)
        self.assertIn("PALM60", [c for o in (await self.ok(MEM, "/offers"))["active"] for c in o["codes"]])
        oid = (await self.ok(MEM, "/offers", {"text": "البيك 🍗\nخصم 25% على الوجبات\nالكود: BAIK25"}))["id"]
        self.assertFalse([p for p in self.pushes if "عرض" in p[1]])
        # the same offer pasted again is not added twice
        await self.fails(ORG, "/offers", {"text": "البيك\nخصم 25%\nالكود: BAIK25"}, "موجود")
        await self.fails(ORG, "/offers", {"text": "hi"}, "الصق")
        # two people say the code doesn't work: it's hidden
        self.assertFalse((await self.ok(ORG, f"/offers/{oid}/report", {}))["hidden"])
        mine = next(o for o in (await self.ok(ORG, "/offers"))["active"] if o["id"] == oid)
        self.assertEqual((mine["reports"], mine["reported"]), (1, True))
        self.assertTrue((await self.ok(OTHER, f"/offers/{oid}/report", {}))["hidden"])
        self.assertNotIn(oid, [o["id"] for o in (await self.ok(ORG, "/offers"))["active"]])

    # ---------- English ----------

    async def test_errors_follow_the_app_language(self):
        await self.fails(ORG, "/orders", {"restaurant_id": 999999}, "اختر مطعماً")
        await self.fails(ORG, "/orders", {"restaurant_id": 999999}, "Pick a restaurant", lang="en")
        await self.fails(ORG, "/orders", {"restaurant_id": 999999}, "اختر مطعماً", lang="fr")  # unknown: Arabic
        await self.fails(ORG, "/orders", {}, "Invalid data", lang="en")  # caught by the middleware
        await self.fails(ORG, "/pay", {"to": MEM, "amount": "x"}, "valid amount", lang="en")
        # the next request on the same connection is Arabic again
        await self.fails(ORG, "/orders", {"restaurant_id": 999999}, "اختر مطعماً")
        me = await self.ok(ORG, "/me", lang="en")
        self.assertEqual((me["currency"], me["platforms"]["hungerstation"]), ("SAR", "HungerStation"))

    async def test_language_is_saved(self):
        self.assertEqual((await self.ok(MEM, "/me"))["user"]["lang"], "ar")
        await self.ok(MEM, "/lang", {"lang": "en"})
        self.assertEqual((await self.ok(MEM, "/me"))["user"]["lang"], "en")
        self.assertEqual(db.get_user(MEM)["lang"], "en")
        await self.fails(MEM, "/lang", {"lang": "fr"}, "Pick a language", lang="en")
        self.assertEqual(db.get_user(MEM)["lang"], "en")

    async def test_menu_in_english_falls_back_to_arabic(self):
        rid = await self.restaurant()
        db.set_english("restaurants", rid, "name_en", "Test Diner")
        menu = {i["name"]: i for i in (await self.ok(ORG, f"/restaurants/{rid}"))["menu"]}
        db.set_english("items", menu["برجر دجاج"]["id"], "name_en", "Chicken Burger")
        db.set_english("items", menu["برجر دجاج"]["id"], "section_en", "Burgers")
        db.set_english("items", menu["بطاطس"]["id"], "description_en", "Crispy fries")
        small = next(v for v in menu["بطاطس"]["variants"] if v["name"] == "صغير")
        db.set_english("variants", small["id"], "name_en", "Small")
        r = await self.ok(ORG, f"/restaurants/{rid}", lang="en")
        self.assertEqual(r["name"], "Test Diner")
        en = {i["id"]: i for i in r["menu"]}
        burger, fries, pepsi = (en[menu[n]["id"]] for n in ("برجر دجاج", "بطاطس", "بيبسي"))
        self.assertEqual((burger["name"], burger["section"]), ("Chicken Burger", "Burgers"))
        self.assertEqual(fries["section"], "Burgers")  # one English name for the whole section
        self.assertEqual((fries["name"], fries["about"]), ("بطاطس", "Crispy fries"))  # no English name yet
        self.assertEqual([v["name"] for v in fries["variants"]], ["Small", "كبير"])
        self.assertEqual((pepsi["name"], pepsi["section"]), ("بيبسي", "مشروبات"))
        # Arabic is unchanged
        self.assertEqual((await self.ok(ORG, f"/restaurants/{rid}"))["name"], db.get_restaurant(rid)["name"])
        # order lines and lists use the English names too
        oid = await self.order(rid)
        od = await self.ok(MEM, f"/orders/{oid}")
        await self.ok(MEM, f"/orders/{oid}/lines", {"variant_id": self.variant(od, "بطاطس", "صغير")})
        line = self.line_of(await self.ok(MEM, f"/orders/{oid}", lang="en"), MEM)
        self.assertEqual((line["item"], line["variant"]), ("بطاطس", "Small"))
        self.assertEqual(self.line_of(await self.ok(MEM, f"/orders/{oid}"), MEM)["variant"], "صغير")
        listed = next(x for x in (await self.ok(MEM, "/restaurants", lang="en"))["restaurants"] if x["id"] == rid)
        self.assertEqual(listed["name"], "Test Diner")
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}", lang="en"))["restaurant"], "Test Diner")
        # new prices from the menu text keep the English size name
        await self.ok(ORG, f"/restaurants/{rid}/items", {"text": "بطاطس: صغير 6، كبير 9"})
        fries = next(i for i in (await self.ok(ORG, f"/restaurants/{rid}", lang="en"))["menu"] if i["id"] == fries["id"])
        self.assertEqual([(v["name"], v["price"]) for v in fries["variants"]], [("Small", 600), ("كبير", 900)])

    async def test_editing_in_english_writes_the_english_names(self):
        rid = await self.restaurant()
        menu = {i["name"]: i for i in (await self.ok(ORG, f"/restaurants/{rid}"))["menu"]}
        await self.ok(ORG, f"/items/{menu['بيبسي']['id']}", {"name": "Pepsi"}, lang="en")
        await self.ok(ORG, f"/restaurants/{rid}", {"name": "Diner"}, lang="en")
        self.assertEqual(db.get_item(menu["بيبسي"]["id"])["name"], "بيبسي")
        self.assertEqual(db.get_item(menu["بيبسي"]["id"])["name_en"], "Pepsi")
        self.assertEqual(db.get_restaurant(rid)["name_en"], "Diner")
        # moving a dish to a section picked by its English name keeps the Arabic section
        db.set_english("items", menu["بيبسي"]["id"], "section_en", "Drinks")
        await self.ok(ORG, f"/items/{menu['برجر دجاج']['id']}", {"section": "Drinks"}, lang="en")
        self.assertEqual(tuple(db.get_item(menu["برجر دجاج"]["id"])[c] for c in ("section", "section_en")),
                         ("مشروبات", "Drinks"))

    async def test_push_goes_out_in_each_persons_language(self):
        sent = []
        saved = push._send_one, config.TEST_MODE
        push._send_one = lambda sub, payload, ttl=3600: sent.append((sub["user_id"], json.loads(payload))) or True
        config.TEST_MODE = False
        try:
            for uid in (ORG, MEM):
                db.add_push_sub(uid, f"https://push.example/{uid}", "k", "a")
            await self.ok(MEM, "/lang", {"lang": "en"})
            await real_send([ORG, MEM], ("🍽 طلب جديد", "🍽 New order"), ("أضف طلبك", "Add yours"), "/#/order/1")
            got = {u: (p["title"], p["body"]) for u, p in sent}
            self.assertEqual(got, {ORG: ("🍽 طلب جديد", "أضف طلبك"), MEM: ("🍽 New order", "Add yours")})
            sent.clear()
            await real_send([MEM], "plain", ("ع", ""), "/")  # a plain text, or no English: as is
            self.assertEqual((sent[0][1]["title"], sent[0][1]["body"]), ("plain", "ع"))
        finally:
            push._send_one, config.TEST_MODE = saved
            for uid in (ORG, MEM):
                db.delete_push_sub(f"https://push.example/{uid}")
        # the app's pushes carry both, with the restaurant's English name, even from an English request
        rid = await self.restaurant()
        db.set_english("restaurants", rid, "name_en", "Grill House")
        await self.ok(ORG, "/orders", {"restaurant_id": rid, "cutoff": {"minutes": 30}, "close": {"after": 0},
                                       "delivery": "6", "service": "0"}, lang="en")
        title, body = self.raw_pushes[-1][1:]
        self.assertEqual(title, (f"🍽 طلب جديد من {db.get_restaurant(rid)['name']}", "🍽 New order from Grill House"))
        self.assertIn("فتح طلباً", body[0])
        self.assertIn("started an order", body[1])

    async def test_vote_with_english_type_names(self):
        a, b = await self.restaurant(), await self.restaurant()
        db.set_english("restaurants", a, "name_en", "Grill A")
        db.set_english("restaurants", b, "name_en", "Grill B")
        await self.ok(ORG, f"/restaurants/{a}", {"types": "مشاوي تجربة"})
        db.set_english("restaurants", a, "category_en", "Test Grill")
        # typed in English: saved under the Arabic name, so both are the same type in votes
        await self.ok(ORG, f"/restaurants/{b}", {"types": "test grill"}, lang="en")
        self.assertEqual(db.get_restaurant(b)["category"], "مشاوي تجربة")
        self.assertIn("Test Grill", (await self.ok(ORG, "/restaurants", lang="en"))["types"])
        listed = {r["id"]: r for r in (await self.ok(ORG, "/restaurants", lang="en"))["restaurants"]}
        self.assertEqual((listed[a]["types"], listed[b]["types"]), (["Test Grill"], ["Test Grill"]))
        await self.ok(ORG, "/vote", {"type": 10, "rest": 10, "add": 30, "close": 0}, lang="en")
        v = (await self.ok(MEM, "/vote", lang="en"))["vote"]
        self.assertEqual(v["status"], "type")
        pick = next(o["index"] for o in v["options"] if o["label"] == "Test Grill")
        self.assertIn("مشاوي تجربة", [o["label"] for o in (await self.ok(MEM, "/vote"))["vote"]["options"]])
        await self.ok(MEM, f"/vote/{v['id']}/cast", {"round": v["round"], "index": pick}, lang="en")
        await self.ok(ORG, f"/vote/{v['id']}/end", {"round": v["round"]}, lang="en")
        v = (await self.ok(MEM, "/vote", lang="en"))["vote"]
        self.assertEqual((v["status"], v["category"]), ("restaurant", "Test Grill"))
        self.assertEqual(sorted(o["label"] for o in v["options"]), ["Grill A", "Grill B"])
        pick = next(o["index"] for o in v["options"] if o["label"] == "Grill B")
        await self.ok(MEM, f"/vote/{v['id']}/cast", {"round": v["round"], "index": pick}, lang="en")
        await self.ok(ORG, f"/vote/{v['id']}/end", {"round": v["round"]}, lang="en")
        orders = (await self.ok(MEM, "/home", lang="en"))["orders"]
        self.assertTrue(any(o["restaurant_id"] == b and o["restaurant"] == "Grill B" for o in orders))
        self.assertIn("Grill B", [p[1] for p in self.raw_pushes if isinstance(p[1], tuple)][-1][1])


class SplitTest(WebBase):
    """A bill paid outside the app, split in it: each share lands on the balance like an app order."""

    @staticmethod
    def today(days=0):
        from datetime import datetime, timedelta
        return (datetime.now(config.TZ) + timedelta(days=days)).strftime("%Y-%m-%d")

    async def split(self, uid=ORG, **kw):
        body = {"restaurant_id": None, "restaurant_name": f"مطعم برا {next(SEQ)}", "date": self.today(),
                "payer_id": ORG, "mode": "each", "delivery": "15", "service": "0", "total": "",
                "people": [{"user_id": MEM, "amount": "32"}, {"user_id": OTHER, "amount": "28"},
                           {"user_id": ORG, "amount": "25"}]}
        body.update(kw)
        return (await self.ok(uid, "/splits", body))["id"]

    async def owes(self, debtor, creditor):
        return next((x["amount"] for x in (await self.ok(debtor, "/money"))["owe"] if x["user"]["id"] == creditor), 0)

    async def test_a_split_puts_each_share_on_the_balance(self):
        mem, other, org = await self.owes(MEM, ORG), await self.owes(OTHER, ORG), await self.owes(ORG, ORG)
        oid = await self.split()
        self.assertEqual(await self.owes(MEM, ORG), mem + 3200 + 500)
        self.assertEqual(await self.owes(OTHER, ORG), other + 2800 + 500)
        self.assertEqual(await self.owes(ORG, ORG), org)  # the payer's own share is no debt
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual((od["kind"], od["status"], od["meal_on"]), ("split", "finalized", self.today()))
        self.assertEqual(od["recorded_by"]["id"], ORG)
        self.assertEqual({s["user"]["id"]: s["total"] for s in od["shares"]}, {MEM: 3700, OTHER: 3300, ORG: 3000})
        self.assertEqual((od["delivery_fee"], od["mode"]), (1500, "each"))
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["can_edit"], False)

    async def test_someone_else_paid_and_the_recorder_ate_too(self):
        mem, other = await self.owes(MEM, ORG), await self.owes(OTHER, ORG)
        self.pushes.clear()
        oid = await self.split(MEM, payer_id=ORG, delivery="0",
                               people=[{"user_id": MEM, "amount": "20"}, {"user_id": OTHER, "amount": "28"}])
        self.assertEqual(await self.owes(MEM, ORG), mem + 2000)  # the recorder's own share is a debt to the payer
        self.assertEqual(await self.owes(OTHER, ORG), other + 2800)
        to = {u: (t, b) for uids, t, b in self.pushes for u in (uids or [])}
        self.assertIn("نصيبك", to[OTHER][1])
        self.assertIn("Omar Org", to[OTHER][1])
        self.assertIn("دفعتها", to[ORG][0])
        self.assertIn("48", to[ORG][1])  # the recorder's 20 + the other's 28
        self.assertNotIn(MEM, to)
        self.assertEqual((await self.ok(OTHER, f"/orders/{oid}"))["creator"]["id"], ORG)

    async def test_equal_split_adds_up(self):
        oid = await self.split(mode="equal", total="100", delivery="0")
        shares = [s["total"] for s in (await self.ok(ORG, f"/orders/{oid}"))["shares"]]
        self.assertEqual(sum(shares), 10000)
        self.assertTrue(all(abs(s - 3333) <= 1 for s in shares), shares)
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}"))["mode"], "equal")

    async def test_split_inputs_are_checked(self):
        good = {"restaurant_id": None, "restaurant_name": "مطعم برا", "date": self.today(), "payer_id": ORG,
                "mode": "each", "delivery": "0", "service": "0", "total": "",
                "people": [{"user_id": MEM, "amount": "10"}]}
        bad = lambda **kw: {**good, **kw}  # noqa: E731
        await self.fails(ORG, "/splits", bad(restaurant_name=" "), "مطعم")
        await self.fails(ORG, "/splits", bad(people=[{"user_id": MEM, "amount": "5"}, {"user_id": MEM, "amount": "6"}]), "مكرر")
        await self.fails(ORG, "/splits", bad(people=[{"user_id": ORG, "amount": "5"}]), "غير اللي دفع")
        await self.fails(ORG, "/splits", bad(people=[{"user_id": MEM, "amount": "0"}]), "مبلغ")
        await self.fails(ORG, "/splits", bad(date=self.today(1)), "تاريخ")
        await self.fails(ORG, "/splits", bad(date="2026-13-01"), "تاريخ")
        await self.fails(ORG, "/splits", bad(date=self.today(-400)), "تاريخ")
        await self.fails(ORG, "/splits", bad(payer_id=424242), "مين دفع")
        await self.fails(ORG, "/splits", bad(people=[{"user_id": 424242, "amount": "5"}]), "غير معروف")
        await self.fails(ORG, "/splits", bad(mode="equal", total="0"), "الإجمالي")
        await self.fails(ORG, "/splits", bad(people=[]), "غير اللي دفع")
        oid = await self.split(people=[{"user_id": MEM, "amount": "١٢٫٥"}], delivery="0")
        self.assertEqual([s["total"] for s in (await self.ok(ORG, f"/orders/{oid}"))["shares"]], [1250])

    async def test_typed_restaurant_names(self):
        rid = await self.restaurant()
        name = db.get_restaurant(rid)["name"]
        oid = await self.split(restaurant_name=f"  {name.upper()} ")
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}"))["restaurant_id"], rid)
        a = await self.ok(ORG, f"/orders/{await self.split(restaurant_name='Cafe Outside')}")
        b = await self.ok(ORG, f"/orders/{await self.split(restaurant_name='cafe outside')}")
        self.assertEqual(a["restaurant_id"], b["restaurant_id"])
        self.assertEqual(a["restaurant"], "Cafe Outside")
        listed = [r["id"] for r in (await self.ok(ORG, "/restaurants"))["restaurants"]]
        self.assertIn(rid, listed)
        self.assertNotIn(a["restaurant_id"], listed)
        oid = await self.split(restaurant_id=rid, restaurant_name="")
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}"))["restaurant_id"], rid)

    async def test_a_split_is_not_a_running_order(self):
        oid = await self.split()
        latest = await self.ok(MEM, "/latest")
        self.assertTrue(latest is None or latest["id"] != oid)
        self.assertNotIn(oid, [o["id"] for o in (await self.ok(MEM, "/home"))["orders"]])
        past = next(o for o in (await self.ok(MEM, "/past"))["orders"] if o["id"] == oid)
        self.assertEqual((past["kind"], past["meal_on"], past["me"]["share"]), ("split", self.today(), 3700))

    async def test_split_photo(self):
        saved = service.RECEIPTS
        service.RECEIPTS = Path(tempfile.mkdtemp())
        try:
            jpeg = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 20).decode()
            png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
            await self.fails(ORG, "/splits", {"restaurant_name": "مطعم برا", "date": self.today(), "payer_id": ORG,
                                              "mode": "each", "people": [{"user_id": MEM, "amount": "10"}], "image": png},
                             "الصورة")
            oid = await self.split(image=jpeg)
            self.assertTrue((await self.ok(ORG, f"/orders/{oid}"))["receipt"])
        finally:
            service.RECEIPTS = saved

    # ---------- edit and delete ----------

    @staticmethod
    def body_of(od, people, payer=ORG):
        return {"restaurant_id": od["restaurant_id"], "restaurant_name": "", "date": od["meal_on"], "payer_id": payer,
                "mode": "each", "delivery": str(od["delivery_fee"] / 100), "service": "0", "total": "",
                "people": [{"user_id": u, "amount": a} for u, a in people]}

    def pushed_to(self):
        return {u: (t, b) for uids, t, b in self.pushes for u in (uids or [])}

    async def test_edit_a_split_moves_the_balance(self):
        other_before = await self.owes(OTHER, ORG)
        oid = await self.split()
        mem = await self.owes(MEM, ORG)
        od = await self.ok(ORG, f"/orders/{oid}")
        self.assertTrue(od["can_edit"])
        self.pushes.clear()
        body = self.body_of(od, [(MEM, "40"), (OTHER, "28"), (ORG, "25")])
        self.assertEqual((await self.ok(ORG, f"/splits/{oid}", body))["id"], oid)
        self.assertEqual(await self.owes(MEM, ORG), mem + 800)
        to = self.pushed_to()
        self.assertIn("عدّل", to[MEM][0])
        self.assertIn("45", to[MEM][1])  # 40 + 5 of the delivery
        self.assertNotIn(OTHER, to)  # their share didn't change
        self.assertNotIn(ORG, to)  # the one editing
        self.pushes.clear()
        await self.ok(ORG, f"/splits/{oid}", self.body_of(od, [(MEM, "40"), (ORG, "25")]))
        self.assertEqual(await self.owes(OTHER, ORG), other_before)
        self.assertIn("شالك", self.pushed_to()[OTHER][1])
        self.assertEqual([s["user"]["id"] for s in (await self.ok(ORG, f"/orders/{oid}"))["shares"]], [MEM, ORG])

    async def test_delete_a_split(self):
        mem, other = await self.owes(MEM, ORG), await self.owes(OTHER, ORG)
        oid = await self.split()
        self.pushes.clear()
        await self.ok(ORG, f"/splits/{oid}", {}, method="DELETE")
        self.assertEqual((await self.owes(MEM, ORG), await self.owes(OTHER, ORG)), (mem, other))
        self.assertNotIn(oid, [o["id"] for o in (await self.ok(MEM, "/past"))["orders"]])
        od = await self.ok(MEM, f"/orders/{oid}")
        self.assertEqual((od["status"], od["can_edit"]), ("deleted", False))
        to = self.pushed_to()
        self.assertIn("حذف", to[MEM][0])
        self.assertIn("حذف", to[OTHER][0])
        self.assertNotIn(ORG, to)
        self.assertFalse((await self.call(ORG, f"/splits/{oid}", {}, method="DELETE"))["ok"])
        await self.fails(ORG, f"/splits/{oid}", self.body_of(od, [(MEM, "10")]))

    async def test_only_recorder_or_payer_and_not_after_a_payment(self):
        oid = await self.split(MEM, payer_id=ORG, delivery="0",
                               people=[{"user_id": MEM, "amount": "20"}, {"user_id": OTHER, "amount": "28"}])
        od = await self.ok(ORG, f"/orders/{oid}")
        body = self.body_of(od, [(MEM, "20"), (OTHER, "30")])
        await self.fails(OTHER, f"/splits/{oid}", body, "سجّل")
        self.assertFalse((await self.ok(OTHER, f"/orders/{oid}"))["can_edit"])
        self.assertTrue((await self.ok(MEM, f"/orders/{oid}"))["can_edit"])
        await self.ok(MEM, f"/splits/{oid}", body)
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}"))["recorded_by"]["id"], MEM)  # an edit keeps who recorded it
        await self.ok(ORG, f"/splits/{oid}", body)
        await self.ok(OTHER, "/pay", {"to": ORG, "amount": "5", "method": "cash"})
        await self.fails(MEM, f"/splits/{oid}", body, "حوّل")
        j = await self.call(ORG, f"/splits/{oid}", {}, method="DELETE")
        self.assertFalse(j["ok"])
        self.assertIn("حوّل", j["error"])
        self.assertFalse((await self.ok(ORG, f"/orders/{oid}"))["can_edit"])

    async def test_changing_who_paid_tells_everyone_who_now_gets_the_money(self):
        oid = await self.split()
        od = await self.ok(ORG, f"/orders/{oid}")
        self.pushes.clear()
        await self.ok(ORG, f"/splits/{oid}", self.body_of(od, [(MEM, "32"), (OTHER, "28"), (ORG, "25")], payer=OTHER))
        to = self.pushed_to()
        self.assertIn("Sami Other", to[MEM][1])  # the same amount, but now owed to someone else
        self.assertIn("لك", to[OTHER][1])
        self.assertEqual((await self.ok(MEM, f"/orders/{oid}"))["creator"]["id"], OTHER)
        # the database is shared between tests, and others count on MEM owing ORG only
        await self.ok(ORG, f"/splits/{oid}", {}, method="DELETE")

    async def test_a_split_never_becomes_a_running_order(self):
        oid = await self.split()
        await self.fails(ORG, f"/orders/{oid}/ordered", {"minutes": 30}, "قطة")
        await self.fails(ORG, f"/orders/{oid}/arrived", {}, "قطة")
        latest = await self.ok(MEM, "/latest")
        self.assertTrue(latest is None or latest["id"] != oid)
        await self.ok(ORG, f"/splits/{oid}", {}, method="DELETE")
        await self.fails(ORG, f"/orders/{oid}/cancel", {}, "قطة")  # a deleted split stays out of the history
        self.assertNotIn(oid, [o["id"] for o in (await self.ok(MEM, "/past"))["orders"]])

    async def test_an_app_order_is_not_a_split(self):
        oid = await self.order(await self.restaurant())
        od = await self.ok(ORG, f"/orders/{oid}")
        self.assertEqual(od["kind"], "")
        await self.fails(ORG, f"/splits/{oid}", {"restaurant_name": "x", "date": self.today(), "payer_id": ORG,
                                                 "mode": "each", "people": [{"user_id": MEM, "amount": "10"}]})
        self.assertFalse((await self.call(ORG, f"/splits/{oid}", {}, method="DELETE"))["ok"])
        self.assertEqual((await self.ok(ORG, f"/orders/{oid}"))["status"], "open")


if __name__ == "__main__":
    unittest.main()
