"""Build-your-own rules (foodbot/builder.py) on the made-up configs in menus/example-bowl.json and example-salad.json."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))  # before foodbot reads its settings

from foodbot import builder  # noqa: E402

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "menus", "example-bowl.json")
SALAD = os.path.join(os.path.dirname(__file__), "..", "menus", "example-salad.json")


def config(**change):
    raw = json.load(open(EXAMPLE, encoding="utf-8"))
    raw.update(change)
    return builder.parse(json.dumps(raw))[0]


def salad_config(**change):
    raw = json.load(open(SALAD, encoding="utf-8"))
    raw.update(change)
    return builder.parse(json.dumps(raw))[0]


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
            ({"sections": raw["sections"] + raw["sections"][:1]}, "twice"),
            ({"sections": []}, "sections"),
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



class SaladTest(unittest.TestCase):
    """A second builder whose sections, limits and free counts all come from its config."""

    def setUp(self):
        self.cfg = salad_config()  # salad 18 SAR, 10% off

    def clean(self, **picks):
        return builder.clean(self.cfg, picks)

    def price(self, **picks):
        return builder.quote(self.cfg, self.clean(**picks))

    def test_sections_come_from_the_config(self):
        self.assertEqual([(s["key"], s["draw"], s["free"], s["max_each"]) for s in self.cfg["sections"]], [
            ("base", "leaves", 0, 1), ("protein", "pieces", 0, 5), ("addon", "pieces", 2, 5),
            ("premium", "pieces", 1, 5), ("garnish", "pieces", 1, 5), ("dressing", "sauce", 1, 5)])
        self.assertEqual((self.cfg["id"], self.cfg["noun"], self.cfg["emoji"]), ("salad", ["سلطة", "salad"], "🥗"))
        self.assertEqual(self.cfg["includes"][1], "a base, 2 add-ons, a premium add-on, a garnish and a sauce")

    def test_greens_are_free_and_kale_costs_its_price(self):
        self.assertEqual(self.price(base=["romaine", "rocca"])["total"], 1800)
        q = self.price(base=["romaine", "kale"])
        self.assertEqual((q["total"], q["costs"]["kale"], q["costs"]["romaine"]), (2300, 500, 0))

    def test_each_green_can_be_picked_once(self):
        with self.assertRaises(builder.Invalid):
            self.clean(base=["romaine"], qty={"romaine": 2})

    def test_free_slots_go_to_the_priciest_in_every_section_whatever_the_order(self):
        a = self.price(base=["romaine"], addon=["cucumber", "tomato", "corn"], premium=["feta", "avocado"],
                       garnish=["sumac", "walnut"], dressing=["ranch", "lemon"])
        b = self.price(base=["romaine"], addon=["corn", "tomato", "cucumber"], premium=["avocado", "feta"],
                       garnish=["walnut", "sumac"], dressing=["lemon", "ranch"])
        # add-ons: corn (3) and one 2-riyal free; premium: avocado free; garnish: walnuts free; one sauce free
        self.assertEqual(a["total"], 1800 + 200 + 200 + 100 + 200)
        self.assertEqual(a["total"], b["total"])
        self.assertEqual((a["costs"]["corn"], a["costs"]["avocado"], a["costs"]["feta"], a["costs"]["walnut"],
                          a["costs"]["sumac"]), (0, 0, 200, 0, 100))

    def test_more_of_one_item_uses_the_free_slots_first(self):
        q = self.price(base=["romaine"], premium=["feta"], qty={"feta": 2})
        self.assertEqual((q["costs"]["feta"], q["total"]), (200, 2000))

    def test_limits_count_kinds_and_a_base_is_needed(self):
        with self.assertRaises(builder.Invalid):
            self.clean(base=["romaine"], addon=["cucumber", "tomato", "beet", "corn"])
        p = self.clean(base=["romaine"], addon=["cucumber", "tomato", "beet"], qty={"cucumber": 2, "tomato": 2})
        self.assertEqual(p["qty"], {"cucumber": 2, "tomato": 2})
        with self.assertRaises(builder.Invalid):
            self.clean(addon=["cucumber"])

    def test_on_the_side_needs_a_sauce(self):
        self.assertFalse(self.clean(base=["romaine"], side=True)["side"])
        self.assertTrue(self.clean(base=["romaine"], dressing=["ranch"], side=True)["side"])

    def test_a_salad_in_both_languages(self):
        p = self.clean(base=["romaine", "rocca"], protein=["chicken"], addon=["cucumber"], premium=["avocado"],
                       garnish=["walnut"], dressing=["ranch"], side=True, qty={"chicken": 2})
        snap = json.loads(builder.snapshot(self.cfg, p))
        self.assertEqual((snap["v"], snap["builder"]), (2, "salad"))
        self.assertEqual(builder.describe(snap, en=False), [
            "الأساس: خس روماني، جرجير", "البروتين: دجاج مشوي ×2", "الإضافات: خيار", "إضافات فاخرة: أفوكادو",
            "الجارنش: جوز", "الصلصات: رانش (على جنب)"])
        self.assertEqual(builder.describe(snap, en=True), [
            "Base: Romaine, Rocca", "Protein: Grilled Chicken ×2", "Add-ons: Cucumber", "Premium add-ons: Avocado",
            "Garnish: Walnuts", "Sauces: Ranch (on the side)"])
        bare = json.loads(builder.snapshot(self.cfg, self.clean(base=["kale"])))
        self.assertEqual(builder.describe(bare, en=True), ["Base: Kale", "Sauces: none"])

    def test_the_same_salad_has_the_same_key(self):
        a = self.clean(base=["romaine"], garnish=["walnut"])
        self.assertEqual(builder.key_of(a), builder.key_of(self.clean(base=["romaine"], garnish=["walnut"])))
        self.assertNotEqual(builder.key_of(a), builder.key_of(self.clean(base=["romaine"], garnish=["sumac"])))


class ManyBuildersTest(unittest.TestCase):
    def setUp(self):
        self.bowl = {**json.load(open(EXAMPLE, encoding="utf-8")), "id": "bowl"}
        self.salad = json.load(open(SALAD, encoding="utf-8"))

    def test_a_restaurant_can_have_several_builders(self):
        self.assertEqual([c["id"] for c in builder.parse(json.dumps([self.bowl, self.salad]))], ["bowl", "salad"])
        del self.bowl["id"]
        self.assertEqual([c["id"] for c in builder.parse(json.dumps(self.bowl))], [builder.DEFAULT_ID])
        for bad, word in (([self.bowl, self.salad], "id"), ([self.salad, self.salad], "twice"), ([], "builder")):
            with self.assertRaises(builder.Invalid) as e:
                builder.parse(json.dumps(bad))
            self.assertIn(word, str(e.exception))

    def test_a_builder_is_picked_by_its_id(self):
        r = {"id": 1, "builder": json.dumps([self.bowl, self.salad])}
        self.assertEqual([c["id"] for c in builder.builders(r)], ["bowl", "salad"])
        self.assertEqual((builder.of(r)["id"], builder.of(r, "salad")["id"]), ("bowl", "salad"))
        self.assertIsNone(builder.of(r, "nope"))
        self.salad["sections"][0]["items"] = []  # one broken builder: none of the config is used
        broken = {"id": 1, "builder": json.dumps([self.bowl, self.salad])}
        self.assertEqual((builder.builders(broken), builder.of(broken)), ([], None))
        self.assertEqual(builder.builders({"id": 2, "builder": ""}), [])

    def test_the_app_gets_the_new_fields_and_the_old_ones(self):
        a = builder.app_config(config())
        addon = next(s for s in a["sections"] if s["key"] == "addon")
        base = a["sections"][0]
        self.assertEqual((a["id"], a["emoji"], a["noun"], a["free_addons"]), ("bowl", "🍚", "بول", 2))
        self.assertEqual((addon["free"], addon["included"], base["free"], base["included"], base["draw"], base["max_each"]),
                         (2, 2, 1, 1, "rice", 5))


class SavedBowlTest(unittest.TestCase):
    """Bowls saved on order lines before builders had ids and section names in them."""

    OLD = ('{"v": 1, "name": ["اصنع البول بنفسك", "Build Your Own Bowl"], "picks": {"side": true, "base": ["white", "brown"], '
           '"protein": ["chicken"], "addon": ["corn", "avocado"], "dressing": ["tahini"], "qty": {"corn": 2}}, "discount": 10, '
           '"total": 3500, "pay": 3150, "items": {"white": {"name": ["رز أبيض", "White Rice"], "sec": "base", "premium": false, '
           '"qty": 1, "cost": 0}, "brown": {"name": ["رز بني", "Brown Rice"], "sec": "base", "premium": false, "qty": 1, "cost": 300}, '
           '"chicken": {"name": ["دجاج مشوي", "Grilled Chicken"], "sec": "protein", "premium": false, "qty": 1, "cost": 800}, '
           '"corn": {"name": ["ذرة", "Corn"], "sec": "addon", "premium": false, "qty": 2, "cost": 0}, "avocado": {"name": '
           '["أفوكادو", "Avocado"], "sec": "addon", "premium": true, "qty": 1, "cost": 400}, "tahini": {"name": ["طحينة", "Tahini"], '
           '"sec": "dressing", "premium": false, "qty": 1, "cost": 0}}}')

    def test_an_old_bowl_reads_as_it_did(self):
        snap = json.loads(self.OLD)
        self.assertEqual(builder.describe(snap, en=True), [
            "Base: White Rice, Brown Rice (half and half)", "Protein: Grilled Chicken", "Add-ons: Corn ×2",
            "Premium add-ons: Avocado", "Sauce: Tahini (on the side)"])
        self.assertEqual(builder.describe(snap, en=False), [
            "الرز: رز أبيض، رز بني (نص ونص)", "البروتين: دجاج مشوي", "الإضافات: ذرة ×2", "إضافات مميزة: أفوكادو",
            "الصوص: طحينة (على جنب)"])
        self.assertEqual(builder.builder_of(snap), "bowl")


if __name__ == "__main__":
    unittest.main()
