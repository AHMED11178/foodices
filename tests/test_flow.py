"""End-to-end group flow against a fake Telegram bot and a temporary database."""
import itertools
import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
# set (not removed) so the real .env cannot fill them in: these tests drive the bot inside a group
os.environ["GROUP_ID"] = ""
os.environ["GROUP_FEATURES"] = "1"
os.environ["GROUP_ANNOUNCE"] = "0"

from telegram import Update  # noqa: E402

from foodbot import config, db, hub, jobs, menu, money, orders, push, reports, voting  # noqa: E402
from foodbot.common import on_text  # noqa: E402

CHAT = -100123
ALI, BOB, CAROL = 1, 2, 3
NAMES = {ALI: "Ali", BOB: "Bob", CAROL: "Carol"}


class FakeBot:
    def __init__(self):
        self.ids = itertools.count(1000)
        self.msgs = {}        # message_id -> (text, markup)
        self.answers = []     # callback answers (text, alert)

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        mid = next(self.ids)
        self.msgs[mid] = (text, reply_markup)
        return SimpleNamespace(message_id=mid)

    async def edit_message_text(self, text, chat_id=None, message_id=None, reply_markup=None, **kw):
        self.msgs[message_id] = (text, reply_markup)

    async def edit_message_reply_markup(self, chat_id=None, message_id=None, reply_markup=None, **kw):
        self.msgs[message_id] = (self.msgs[message_id][0], reply_markup)

    async def delete_message(self, chat_id, message_id, **kw):
        self.msgs.pop(message_id, None)

    async def answer_callback_query(self, callback_query_id, text=None, show_alert=None, **kw):
        self.answers.append((text, bool(show_alert)))

    # helpers
    def last_id(self):
        return max(self.msgs)

    def buttons(self, mid):
        markup = self.msgs[mid][1]
        return [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row] if markup else []

    def data(self, mid, label_part):
        for text, data in self.buttons(mid):
            if label_part in text:
                return data
        raise AssertionError(f"no button with {label_part!r} in {self.buttons(mid)}")


class FlowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = FakeBot()
        hub.bot = self.bot  # app events mirror to this fake group chat
        saved = push.send, config.GROUP_ID, config.GROUP_FEATURES, config.GROUP_ANNOUNCE

        async def no_push(*a, **k):  # never a real notification from a test
            pass
        # set here too: another test module may have loaded the settings before the environment above was set
        push.send, config.GROUP_ID, config.GROUP_FEATURES, config.GROUP_ANNOUNCE = no_push, None, True, False

        def restore():
            push.send, config.GROUP_ID, config.GROUP_FEATURES, config.GROUP_ANNOUNCE = saved
        self.addCleanup(restore)
        self.ctx = SimpleNamespace(bot=self.bot, application=SimpleNamespace(bot_data={}))
        self.uid = itertools.count(1)

    def user(self, uid):
        return {"id": uid, "is_bot": False, "first_name": NAMES[uid]}

    def chat(self):
        return {"id": CHAT, "type": "supergroup", "title": "Food"}

    async def cmd(self, uid, text, handler):
        cmd = text.split()[0]
        u = Update.de_json({"update_id": next(self.uid), "message": {
            "message_id": next(self.bot.ids), "date": 0, "chat": self.chat(), "from": self.user(uid),
            "text": text, "entities": [{"type": "bot_command", "offset": 0, "length": len(cmd)}]}}, self.bot)
        await handler(u, self.ctx)
        return self.bot.last_id()

    async def say(self, uid, text):
        mid = next(self.bot.ids)
        self.bot.msgs[mid] = (text, None)
        u = Update.de_json({"update_id": next(self.uid), "message": {
            "message_id": mid, "date": 0, "chat": self.chat(), "from": self.user(uid), "text": text}}, self.bot)
        await on_text(u, self.ctx)

    async def press(self, uid, mid, data, handler):
        u = Update.de_json({"update_id": next(self.uid), "callback_query": {
            "id": "1", "from": self.user(uid), "chat_instance": "x", "data": data,
            "message": {"message_id": mid, "date": 0, "chat": self.chat(),
                        "from": {"id": 999, "is_bot": True, "first_name": "bot"}, "text": "x"}}}, self.bot)
        await handler(u, self.ctx)

    async def tap(self, uid, mid, label, handler):
        await self.press(uid, mid, self.bot.data(mid, label), handler)

    def owed(self, debtor, creditor):
        return money.owed(CHAT, debtor, creditor)

    async def test_full_flow(self):
        b = self.bot
        # ---- menu ----
        m = await self.cmd(ALI, "/menu", menu.cmd_menu)
        await self.tap(ALI, m, "مطعم جديد", menu.on_menu)
        await self.say(ALI, "البيك")
        await self.tap(ALI, m, "إضافة / تعديل", menu.on_menu)
        await self.say(ALI, "بروست: 4 قطع 20، 8 قطع 35\nبيبسي 3\nكلام غير مفهوم")
        self.assertIn("بروست", b.msgs[m][0])
        self.assertIn("لم أفهم", b.msgs[b.last_id()][0])
        rid = db.find_restaurant("البيك")["id"]
        self.assertEqual(len(db.list_items(rid)), 2)

        # Bob can't use Ali's menu buttons
        await self.tap(BOB, m, "رجوع", menu.on_menu)
        self.assertTrue(b.answers[-1][1])

        # ---- new order ----
        w = await self.cmd(ALI, "/new", orders.cmd_new)
        await self.tap(ALI, w, "البيك", orders.on_wizard)
        await self.tap(ALI, w, "بعد 30", orders.on_wizard)
        await self.tap(ALI, w, "+15", orders.on_wizard)
        await self.tap(ALI, w, "اكتب رسوم التوصيل", orders.on_wizard)
        await self.say(ALI, "10")
        await self.tap(ALI, w, "الخدمة مجانية", orders.on_wizard)
        self.assertNotIn(w, b.msgs)  # wizard removed
        o = db.active_orders(CHAT)[0]
        oid, card = o["id"], o["message_id"]
        self.assertEqual((o["delivery_fee"], o["service_fee"], o["status"]), (1000, 0, "open"))
        self.assertEqual(o["close_at"] - o["add_cutoff"], 15 * 60)

        # ---- Bob: 8 pcs with note + custom fries x2 ----
        await self.tap(BOB, card, "أضف طلبي", orders.on_card)
        p = b.last_id()
        await self.tap(BOB, p, "بروست", orders.on_picker)
        await self.tap(BOB, p, "8 قطع", orders.on_picker)
        await self.tap(BOB, p, "1", orders.on_picker)
        await self.tap(BOB, p, "أضف ملاحظة", orders.on_picker)
        await self.say(BOB, "حار")
        await self.tap(BOB, p, "خارج المنيو", orders.on_picker)
        await self.say(BOB, "بطاطس 6")
        await self.tap(BOB, p, "2", orders.on_picker)
        await self.tap(BOB, p, "بدون ملاحظة", orders.on_picker)
        await self.tap(BOB, p, "تم", orders.on_picker)
        bob_lines = db.user_lines(oid, BOB)
        self.assertEqual([(l["item_name"], l["variant_name"], l["qty"], l["note"]) for l in bob_lines],
                         [("بروست", "8 قطع", 1, "حار"), ("بطاطس", "", 2, "")])

        # ---- Ali: pepsi x2 ----
        await self.tap(ALI, card, "أضف طلبي", orders.on_card)
        p = b.last_id()
        await self.tap(ALI, p, "بيبسي", orders.on_picker)
        await self.tap(ALI, p, "2", orders.on_picker)
        await self.tap(ALI, p, "بدون ملاحظة", orders.on_picker)

        # ---- Carol adds, edits via my items, leaves, re-adds ----
        await self.tap(CAROL, card, "أضف طلبي", orders.on_card)
        p = b.last_id()
        await self.tap(CAROL, p, "بيبسي", orders.on_picker)
        await self.tap(CAROL, p, "1", orders.on_picker)
        await self.tap(CAROL, p, "بدون ملاحظة", orders.on_picker)
        await self.tap(CAROL, card, "طلباتي", orders.on_card)
        my = b.last_id()
        await self.tap(CAROL, my, "➕ 1", orders.on_my)
        self.assertEqual(db.user_lines(oid, CAROL)[0]["qty"], 2)
        await self.tap(CAROL, my, "➖ 1", orders.on_my)
        self.assertEqual(db.user_lines(oid, CAROL)[0]["qty"], 1)
        await self.tap(CAROL, card, "انسحاب", orders.on_card)
        self.assertEqual(db.user_lines(oid, CAROL), [])
        await self.tap(CAROL, card, "أضف طلبي", orders.on_card)
        p = b.last_id()
        await self.tap(CAROL, p, "بيبسي", orders.on_picker)
        await self.tap(CAROL, p, "1", orders.on_picker)
        await self.tap(CAROL, p, "بدون ملاحظة", orders.on_picker)
        self.assertIn("Carol", b.msgs[card][0])

        # ---- closing: only creator ----
        await self.tap(BOB, card, "إغلاق الطلب", orders.on_card)
        self.assertTrue(b.answers[-1][1])
        await self.tap(ALI, card, "إغلاق الطلب", orders.on_card)
        self.assertEqual(db.get_order(oid)["status"], "closed")
        self.assertNotIn(f"o:add:{oid}", [d for _, d in b.buttons(card)])
        await self.press(CAROL, card, f"o:add:{oid}", orders.on_card)  # stale button: too late
        self.assertTrue(b.answers[-1][1])

        # ---- bill: fries price 6 -> 7 ----
        await self.tap(ALI, card, "تعديل الفاتورة", orders.on_card)
        bill = b.last_id()
        await self.tap(ALI, bill, "سعر 2", orders.on_bill)
        await self.say(ALI, "7")
        self.assertEqual(db.user_lines(oid, BOB)[1]["unit_price"], 700)

        # ---- finalize ----
        await self.tap(ALI, card, "اعتماد الفاتورة", orders.on_card)
        await self.tap(ALI, card, "نعم، اعتمد", orders.on_card)
        self.assertEqual(db.get_order(oid)["status"], "finalized")
        shares = {s["user_id"]: s["total"] for s in db.get_shares(oid)}
        # items: Ali 6, Bob 35+14=49, Carol 3; delivery 10 split 3.34/3.33/3.33
        self.assertEqual(shares, {ALI: 934, BOB: 5233, CAROL: 633})
        self.assertEqual(self.owed(BOB, ALI), 5233)
        self.assertIn("المطلوب تحويله", b.msgs[b.last_id()][0])

        # ---- Bob pays in full; balance only moves after Ali confirms ----
        bal = await self.cmd(BOB, "/balance", money.cmd_balance)
        await self.tap(BOB, bal, "دفعت لـ Ali", money.on_money)
        await self.tap(BOB, bal, "كامل المبلغ", money.on_money)
        pay = b.last_id()
        self.assertEqual(self.owed(BOB, ALI), 5233)
        await self.tap(BOB, pay, "استلمت", money.on_payment)  # not the receiver
        self.assertTrue(b.answers[-1][1])
        await self.tap(ALI, pay, "استلمت", money.on_payment)
        self.assertEqual(self.owed(BOB, ALI), 0)

        # ---- Carol: too much rejected, 3 pending, rejected, then Ali records cash ----
        bal = await self.cmd(CAROL, "/balance", money.cmd_balance)
        await self.tap(CAROL, bal, "دفعت لـ Ali", money.on_money)
        await self.tap(CAROL, bal, "مبلغ آخر", money.on_money)
        await self.say(CAROL, "50")
        self.assertIn("أكبر من المستحق", b.msgs[b.last_id()][0])
        await self.say(CAROL, "3")
        pay = b.last_id()
        await self.tap(ALI, pay, "لم أستلم", money.on_payment)
        self.assertEqual(self.owed(CAROL, ALI), 633)
        bal = await self.cmd(ALI, "/balance", money.cmd_balance)
        self.assertIn("+6.33", b.msgs[bal][0])
        await self.tap(ALI, bal, "استلمت من Carol", money.on_money)
        await self.tap(ALI, bal, "كامل المبلغ", money.on_money)
        self.assertEqual(self.owed(CAROL, ALI), 0)

        # ---- reports ----
        await self.cmd(BOB, "/history", reports.cmd_history)
        self.assertIn("نصيبك 52.33", b.msgs[b.last_id()][0])
        await self.cmd(BOB, "/month", reports.cmd_month)
        self.assertIn("إجمالي الصرف: 68", b.msgs[b.last_id()][0])

    async def test_shared_bill_restaurant(self):
        b = self.bot
        # restaurant switched to shared mode via /menu; options typed without prices
        m = await self.cmd(ALI, "/menu", menu.cmd_menu)
        await self.tap(ALI, m, "مطعم جديد", menu.on_menu)
        await self.say(ALI, "كوخ البخاري")
        await self.tap(ALI, m, "فاتورة مشتركة", menu.on_menu)
        await self.tap(ALI, m, "إضافة / تعديل", menu.on_menu)
        await self.say(ALI, "دجاج شواية\nدجاج على الفحم")
        rid = db.find_restaurant("كوخ البخاري")["id"]
        self.assertEqual(db.get_restaurant(rid)["shared"], 1)
        self.assertEqual(len(db.list_items(rid)), 2)

        # wizard skips the fee questions
        w = await self.cmd(ALI, "/new", orders.cmd_new)
        await self.tap(ALI, w, "كوخ البخاري", orders.on_wizard)
        await self.tap(ALI, w, "بعد 30", orders.on_wizard)
        await self.tap(ALI, w, "مع وقت الإضافة", orders.on_wizard)
        o = [o for o in db.active_orders(CHAT) if o["restaurant_id"] == rid][0]
        oid, card = o["id"], o["message_id"]
        self.assertIn("سآكل معكم", str(b.buttons(card)))

        async def join(uid, choice):
            await self.tap(uid, card, "سآكل معكم", orders.on_card)
            await self.tap(uid, b.last_id(), choice, orders.on_picker)

        await join(ALI, "شواية")
        await join(BOB, "الفحم")
        await join(CAROL, "شواية")
        # Bob switches; Carol drops out then rejoins: still one line each
        p = b.last_id()
        await self.tap(CAROL, p, "لن آكل", orders.on_picker)
        await self.tap(CAROL, p, "الفحم", orders.on_picker)
        await join(BOB, "شواية")
        self.assertEqual(sorted((l["user_id"], l["item_name"]) for l in db.get_lines(oid)),
                         [(ALI, "دجاج شواية"), (BOB, "دجاج شواية"), (CAROL, "دجاج على الفحم")])
        self.assertIn("دجاج شواية</b> (2)", b.msgs[card][0])

        # finalize is blocked until the total is entered
        await self.tap(ALI, card, "إغلاق الطلب", orders.on_card)
        await self.tap(ALI, card, "اعتماد الفاتورة", orders.on_card)
        self.assertTrue(b.answers[-1][1])
        await self.tap(ALI, card, "تعديل الفاتورة", orders.on_card)
        bill = b.last_id()
        await self.tap(ALI, bill, "إجمالي الفاتورة", orders.on_bill)
        await self.say(ALI, "100")
        await self.tap(ALI, card, "اعتماد الفاتورة", orders.on_card)
        await self.tap(ALI, card, "نعم، اعتمد", orders.on_card)
        shares = {s["user_id"]: s["total"] for s in db.get_shares(oid)}
        self.assertEqual(shares, {ALI: 3334, BOB: 3333, CAROL: 3333})
        self.assertEqual(self.owed(BOB, ALI), 3333)

    async def test_timers_and_cancel(self):
        rid = db.add_restaurant("هرفي", ALI)
        db.upsert_user(ALI, "Ali", None)
        now = db.now()
        # cutoff in 5 min -> reminder; then simulate time passing
        oid = db.create_order(CHAT, rid, ALI, now + 300, now + 600, 0, 0, reminded=False)
        await orders.post_card(self.bot, oid)
        await jobs.tick(self.ctx)
        self.assertEqual(db.get_order(oid)["reminded"], 1)
        self.assertIn("باقي", self.bot.msgs[self.bot.last_id()][0])

        conn = db.conn()
        conn.execute("UPDATE orders SET add_cutoff=?, close_at=? WHERE id=?", (now - 1, now + 600, oid))
        conn.commit()
        await jobs.tick(self.ctx)
        self.assertEqual(db.get_order(oid)["status"], "locked")

        conn.execute("UPDATE orders SET close_at=? WHERE id=?", (now - 1, oid))
        conn.commit()
        await jobs.tick(self.ctx)
        self.assertEqual(db.get_order(oid)["status"], "closed")

        card = db.get_order(oid)["message_id"]
        await self.tap(ALI, card, "إلغاء الطلب", orders.on_card)
        await self.tap(ALI, card, "نعم، ألغِ", orders.on_card)
        self.assertEqual(db.get_order(oid)["status"], "cancelled")
        self.assertEqual(self.bot.buttons(card), [])

    async def start_vote(self, uid):
        w = await self.cmd(uid, "/vote", voting.cmd_vote)
        await self.tap(uid, w, "10 د", voting.on_wizard)   # food type vote
        await self.tap(uid, w, "10 د", voting.on_wizard)   # restaurant vote
        await self.tap(uid, w, "30 د", voting.on_wizard)   # time to add items
        await self.tap(uid, w, "+15 د", voting.on_wizard)  # close after the cutoff
        self.assertNotIn(w, self.bot.msgs)  # wizard removed
        return self.bot.last_id()

    async def test_vote_flow(self):
        b = self.bot
        for rest, cat in (("برجر 1", "برجر"), ("برجر 2", "برجر"), ("شاورما 1", "شاورما")):
            db.set_category(db.add_restaurant(rest, ALI), cat)
        burger2 = db.find_restaurant("برجر 2")["id"]

        card = await self.start_vote(ALI)
        self.assertIn("ماذا نأكل", b.msgs[card][0])
        vid = db.active_vote(CHAT)["id"]

        # food type: Ali burger, Bob shawarma -> tie -> runoff between those two only
        await self.tap(ALI, card, "برجر", voting.on_vote)
        await self.tap(BOB, card, "شاورما", voting.on_vote)
        await self.tap(BOB, card, "شاورما", voting.on_vote)  # voting again doesn't count twice
        self.assertIn("شاورما</b>: 1", b.msgs[card][0])
        await self.tap(BOB, card, "إنهاء التصويت", voting.on_vote)  # organizer only
        self.assertTrue(b.answers[-1][1])
        await self.tap(ALI, card, "إنهاء التصويت", voting.on_vote)
        self.assertIn("تعادل بين", b.msgs[card][0])
        self.assertEqual(b.buttons(card), [])
        runoff = b.last_id()
        self.assertIn("إعادة تصويت", b.msgs[runoff][0])
        picks = [t for t, d in b.buttons(runoff) if d.startswith("v:pick")]
        self.assertEqual(picks, ["برجر (0)", "شاورما (0)"])

        # stale button from the first round is refused
        await self.press(CAROL, card, f"v:pick:{vid}:1:0", voting.on_vote)
        self.assertTrue(b.answers[-1][1])

        # runoff: burger wins 2-1 -> restaurant vote among burger places
        await self.tap(ALI, runoff, "برجر", voting.on_vote)
        await self.tap(BOB, runoff, "برجر", voting.on_vote)
        await self.tap(CAROL, runoff, "شاورما", voting.on_vote)
        await self.tap(ALI, runoff, "إنهاء التصويت", voting.on_vote)
        self.assertIn("الفائز: <b>برجر</b>", b.msgs[runoff][0])
        rest = b.last_id()
        self.assertIn("من أي مطعم", b.msgs[rest][0])
        picks = [t for t, d in b.buttons(rest) if d.startswith("v:pick")]
        self.assertEqual(picks, ["برجر 1 (0)", "برجر 2 (0)"])

        # restaurant vote ends at its deadline -> order opens from the winner
        await self.tap(ALI, rest, "برجر 1", voting.on_vote)
        await self.tap(BOB, rest, "برجر 2", voting.on_vote)
        await self.tap(CAROL, rest, "برجر 2", voting.on_vote)
        conn = db.conn()
        conn.execute("UPDATE votes SET ends_at=? WHERE id=?", (db.now() - 1, vid))
        conn.commit()
        await jobs.tick(self.ctx)
        v = db.get_vote(vid)
        self.assertEqual(v["status"], "done")
        o = db.get_order(v["order_id"])
        self.assertEqual((o["restaurant_id"], o["creator_id"], o["status"]), (burger2, ALI, "open"))
        self.assertEqual(o["close_at"] - o["add_cutoff"], 15 * 60)
        self.assertIn("أضف طلبي", str(b.buttons(o["message_id"])))
        self.assertIn("فاز <b>برجر 2</b>", b.msgs[b.last_id()][0])
        self.assertIsNone(db.active_vote(CHAT))

    async def test_vote_no_votes_and_single_restaurant(self):
        b = self.bot
        for rest, cat in (("كبسة 1", "كبسة"), ("بيتزا 1", "بيتزا"), ("بيتزا 2", "بيتزا")):
            db.set_category(db.add_restaurant(rest, ALI), cat)
        kabsa = db.find_restaurant("كبسة 1")["id"]
        # a restaurant with two types shows up under both
        grill = db.add_restaurant("مشاوي 1", ALI)
        db.set_category(grill, "بيتزا، مشاوي")
        self.assertIn("مشاوي", voting.type_options())
        self.assertEqual(voting.restaurant_options("مشاوي"), [str(grill)])
        self.assertIn(str(grill), voting.restaurant_options("بيتزا"))

        # nobody votes -> cancelled, nothing opens
        card = await self.start_vote(ALI)
        vid = db.active_vote(CHAT)["id"]
        await self.tap(ALI, card, "إنهاء التصويت", voting.on_vote)
        self.assertEqual(db.get_vote(vid)["status"], "cancelled")
        self.assertIn("لم يصوّت أحد", b.msgs[card][0])

        # a type with one restaurant skips the restaurant vote
        card = await self.start_vote(BOB)
        vid = db.active_vote(CHAT)["id"]
        self.assertEqual(await self.cmd(CAROL, "/vote", voting.cmd_vote), b.last_id())  # re-posts the card
        card = b.last_id()
        self.assertIn("ماذا نأكل", b.msgs[card][0])
        await self.tap(CAROL, card, "كبسة", voting.on_vote)
        await self.tap(BOB, card, "إنهاء التصويت", voting.on_vote)
        o = db.get_order(db.get_vote(vid)["order_id"])
        self.assertEqual((o["restaurant_id"], o["creator_id"]), (kabsa, BOB))

        # the organizer can cancel a running vote
        card = await self.start_vote(ALI)
        vid = db.active_vote(CHAT)["id"]
        await self.tap(ALI, card, "إلغاء", voting.on_vote)
        await self.tap(ALI, card, "نعم، ألغِ التصويت", voting.on_vote)
        self.assertEqual(db.get_vote(vid)["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
