"""Bowl builder rules (foodbot/builder.py) on the made-up config in menus/example-bowl.json."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))  # before foodbot reads its settings

from foodbot import builder  # noqa: E402

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "menus", "example-bowl.json")


def config(**change):
    raw = json.load(open(EXAMPLE, encoding="utf-8"))
    raw.update(change)
    return builder.parse(json.dumps(raw))


def bowl(base=("white",), protein=(), addon=(), dressing=(), side=False, qty=None):
    return {"base": list(base), "protein": list(protein), "addon": list(addon), "dressing": list(dressing), "side": side,
            "qty": qty or {}}


class PriceTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config()  # bowl 20 SAR, 10% off, 2 regular add-ons included

    def price(self, **picks):
        return builder.quote(self.cfg, builder.clean(self.cfg, bowl(**picks)))

    def test_the_bowl_price_includes_one_base_and_one_sauce(self):
        q = self.price(dressing=["tahini"])
        self.assertEqual((q["total"], q["pay"], q["off"]), (2000, 1800, 200))
        # a second base and a second sauce cost their price
        q = self.price(base=["white", "brown"], dressing=["tahini", "ranch"])
        self.assertEqual(q["total"], 2000 + 300 + 200)
        self.assertEqual((q["costs"]["white"], q["costs"]["brown"], q["costs"]["tahini"], q["costs"]["ranch"]), (0, 300, 0, 200))

    def test_proteins_always_cost_their_price(self):
        q = self.price(protein=["chicken", "beef"])
        self.assertEqual(q["total"], 2000 + 800 + 1100)

    def test_the_two_priciest_regular_add_ons_are_included_whatever_the_order(self):
        a = self.price(addon=["lettuce", "tomato", "kale"])
        b = self.price(addon=["tomato", "kale", "lettuce"])
        self.assertEqual(a["total"], 2000 + 200)  # kale (3) and one 2-riyal add-on included, the other 2 charged
        self.assertEqual(a["total"], b["total"])
        self.assertEqual((a["costs"]["kale"], a["costs"]["lettuce"], a["costs"]["tomato"]), (0, 0, 200))
        self.assertEqual((b["costs"]["kale"], b["costs"]["tomato"], b["costs"]["lettuce"]), (0, 0, 200))

    def test_premium_add_ons_are_always_charged_and_never_use_an_included_slot(self):
        q = self.price(addon=["avocado", "lettuce", "tomato"])
        self.assertEqual(q["total"], 2000 + 400)
        self.assertEqual((q["costs"]["avocado"], q["costs"]["lettuce"], q["costs"]["tomato"]), (400, 0, 0))

    def test_more_of_a_base_or_sauce_charges_every_one_past_the_included_one(self):
        q = self.price(qty={"white": 2})
        self.assertEqual((q["total"], q["costs"]["white"]), (2000 + 300, 300))
        q = self.price(qty={"white": 3}, dressing=["tahini"])
        self.assertEqual(q["total"], 2000 + 600)
        q = self.price(dressing=["tahini", "ranch"], qty={"tahini": 2})
        self.assertEqual((q["costs"]["tahini"], q["costs"]["ranch"]), (200, 200))
        # half and half with more of the second: only the very first rice is included
        q = self.price(base=["white", "brown"], qty={"brown": 2})
        self.assertEqual((q["costs"]["white"], q["costs"]["brown"]), (0, 600))

    def test_more_of_a_protein_or_premium_add_on_costs_its_price_each_time(self):
        q = self.price(protein=["chicken"], addon=["avocado"], qty={"chicken": 3, "avocado": 2})
        self.assertEqual((q["costs"]["chicken"], q["costs"]["avocado"]), (2400, 800))
        self.assertEqual(q["total"], 2000 + 2400 + 800)

    def test_two_of_one_add_on_use_both_included_slots(self):
        q = self.price(addon=["corn"], qty={"corn": 2})
        self.assertEqual((q["total"], q["costs"]["corn"]), (2000, 0))
        q = self.price(addon=["corn", "tomato"], qty={"corn": 2})
        self.assertEqual((q["costs"]["corn"], q["costs"]["tomato"]), (0, 200))
        # the included slots still go to the priciest units, whatever the order
        q = self.price(addon=["corn", "kale"], qty={"corn": 2, "kale": 2})
        self.assertEqual((q["costs"]["kale"], q["costs"]["corn"], q["total"]), (0, 400, 2400))

    def test_discount_rounds_to_the_nearest_halala(self):
        cfg = config(price=19.5, discount=25)
        q = builder.quote(cfg, builder.clean(cfg, bowl()))
        self.assertEqual((q["total"], q["pay"]), (1950, 1463))  # 1462.5 rounds up


class CleanTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config()

    def test_unknown_repeated_and_misplaced_ids_are_dropped(self):
        p = builder.clean(self.cfg, {"base": ["white", "white", "nope", "chicken"], "addon": ["corn", 5], "side": True})
        self.assertEqual(p, {"base": ["white"], "protein": [], "addon": ["corn"], "dressing": [], "side": False, "qty": {}})

    def test_quantities_are_whole_numbers_up_to_the_limit_for_picked_items_only(self):
        p = builder.clean(self.cfg, bowl(addon=["corn", "kale"], qty={"corn": 3, "kale": 1, "tomato": 2, "white": "x"}))
        self.assertEqual(p["qty"], {"corn": 3})  # x1 is left out; not picked or not a number is dropped
        self.assertEqual(builder.clean(self.cfg, {"base": ["white"]})["qty"], {})  # bowls saved before quantities
        with self.assertRaises(builder.Invalid):
            builder.clean(self.cfg, bowl(qty={"white": builder.MAX_EACH + 1}))
        self.assertEqual(builder.clean(self.cfg, bowl(qty={"white": 0}))["qty"], {})

    def test_limits_and_a_base_are_enforced(self):
        with self.assertRaises(builder.Invalid):
            builder.clean(self.cfg, bowl(base=()))
        cfg = config()
        cfg["sections"][1]["max"] = 1
        with self.assertRaises(builder.Invalid):
            builder.clean(cfg, bowl(protein=["chicken", "beef"]))
        self.assertTrue(builder.clean(self.cfg, bowl(dressing=["ranch"], side=True))["side"])

    def test_the_same_bowl_has_the_same_key(self):
        a = builder.clean(self.cfg, bowl(addon=["corn"], dressing=["tahini"], side=True))
        b = builder.clean(self.cfg, bowl(addon=["corn"], dressing=["tahini"], side=True))
        c = builder.clean(self.cfg, bowl(addon=["corn"], dressing=["tahini"]))
        self.assertEqual(builder.key_of(a), builder.key_of(b))
        self.assertNotEqual(builder.key_of(a), builder.key_of(c))
        d = builder.clean(self.cfg, bowl(addon=["corn"], dressing=["tahini"], qty={"corn": 2}))
        self.assertNotEqual(builder.key_of(c), builder.key_of(d))


class DescribeTest(unittest.TestCase):
    def test_a_bowl_in_both_languages(self):
        cfg = config()
        p = builder.clean(cfg, bowl(base=["white", "brown"], protein=["chicken"], addon=["corn", "avocado"],
                                    dressing=["tahini"], side=True))
        snap = json.loads(builder.snapshot(cfg, p))
        self.assertEqual(snap["pay"], round((2000 + 300 + 800 + 400) * 0.9))
        self.assertEqual(builder.describe(snap, en=True), [
            "Base: White Rice, Brown Rice (half and half)", "Protein: Grilled Chicken", "Add-ons: Corn",
            "Premium add-ons: Avocado", "Sauce: Tahini (on the side)"])
        self.assertEqual(builder.describe(snap, en=False), [
            "الرز: رز أبيض، رز بني (نص ونص)", "البروتين: دجاج مشوي", "الإضافات: ذرة",
            "إضافات مميزة: أفوكادو", "الصوص: طحينة (على جنب)"])
        more = json.loads(builder.snapshot(cfg, builder.clean(cfg, bowl(protein=["chicken"], addon=["corn"],
                                                                         qty={"white": 2, "chicken": 2, "corn": 3}))))
        self.assertEqual(more["items"]["chicken"]["qty"], 2)
        self.assertEqual(builder.describe(more, en=True), [
            "Base: White Rice ×2", "Protein: Grilled Chicken ×2", "Add-ons: Corn ×3", "Sauce: none"])
        self.assertEqual(builder.describe(more, en=False)[0], "الرز: رز أبيض ×2")
        old = json.loads(builder.snapshot(cfg, builder.clean(cfg, bowl())))
        del old["picks"]["qty"]  # saved before quantities
        self.assertEqual(builder.describe(old, en=True), ["Base: White Rice", "Sauce: none"])
        bare = json.loads(builder.snapshot(cfg, builder.clean(cfg, bowl())))
        self.assertEqual(builder.describe(bare, en=True), ["Base: White Rice", "Sauce: none"])


class ConfigTest(unittest.TestCase):
    def test_the_example_is_valid(self):
        cfg = config()
        self.assertEqual((cfg["price"], cfg["discount"], len(cfg["items"])), (2000, 10, 12))
        self.assertEqual(cfg["items"]["white"]["look"], "cilantro")
        self.assertEqual(cfg["items"]["brown"]["look"], "brown")  # defaults to the id

    def test_mistakes_are_explained(self):
        raw = json.load(open(EXAMPLE, encoding="utf-8"))
        bad = [
            ({"kind": "salad"}, "kind"),
            ({"discount": 95}, "discount"),
            ({"sections": raw["sections"][::-1]}, "sections"),
            ({"name": "Bowl"}, "name"),
        ]
        for change, word in bad:
            with self.assertRaises(builder.Invalid) as e:
                builder.parse(json.dumps({**raw, **change}))
            self.assertIn(word, str(e.exception))
        twice = json.loads(json.dumps(raw))
        twice["sections"][3]["items"].append({"id": "white", "name": ["x", "x"], "price": 1})
        with self.assertRaises(builder.Invalid):
            builder.parse(json.dumps(twice))
        premium_base = json.loads(json.dumps(raw))
        premium_base["sections"][0]["items"][0]["premium"] = True
        with self.assertRaises(builder.Invalid):
            builder.parse(json.dumps(premium_base))


if __name__ == "__main__":
    unittest.main()
