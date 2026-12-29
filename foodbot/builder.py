"""Restaurants where people build their dish instead of picking one: a bowl of a base, proteins, add-ons and
dressings, priced by the restaurant's own rules.

A restaurant has a builder when restaurants.builder holds its config (JSON, set with scripts/set_builder.py;
menus/example-bowl.json shows the format). A bowl on an order line keeps its picks in lines.options, with a snapshot
of the names and prices picked, so a later menu change never rewrites past orders.

Any ingredient can be taken more than once (picks["qty"], up to MAX_EACH). Each one counts as a pick for the price.

Prices, in the restaurant's words: the bowl's price includes the first `included` picks of the base and of the
dressing, and `free_addons` regular add-ons. Those included add-on slots go to the priciest regular add-ons picked,
so the order you tap them in never changes the total. Proteins and premium add-ons always cost their price. The
whole total then gets `discount` percent off; that is what the person pays.
"""
import json
import logging
from decimal import ROUND_HALF_UP, Decimal

from .common import tr

log = logging.getLogger(__name__)

SECTIONS = ("base", "protein", "addon", "dressing")
MAX_EACH = 5  # the most of one ingredient in a bowl
# how a bowl is described: (key, Arabic, English); "premium" is the add-ons that are always charged
LABELS = (("base", "الرز", "Base"), ("protein", "البروتين", "Protein"), ("addon", "الإضافات", "Add-ons"),
          ("premium", "إضافات مميزة", "Premium add-ons"), ("dressing", "الصوص", "Sauce"))


class Invalid(ValueError):
    pass


def halalas(sar):
    return int((Decimal(str(sar)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def _pair(v, what):
    if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and x.strip() for x in v)):
        raise Invalid(f"{what}: needs [\"Arabic\", \"English\"]")
    return [v[0].strip(), v[1].strip()]


def _price(v, what):
    try:
        h = halalas(v)
    except Exception:
        raise Invalid(f"{what}: price must be a number")
    if h < 0:
        raise Invalid(f"{what}: price can't be negative")
    return h


def _count(v, what, default=0):
    v = default if v is None else v
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise Invalid(f"{what} must be a whole number, 0 or more")
    return v


def parse(text):
    """Config JSON -> the config, checked and with prices in halalas. Raises Invalid with what is wrong."""
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise Invalid(f"not valid JSON: {e}")
    if not isinstance(raw, dict) or raw.get("kind") != "bowl":
        raise Invalid('"kind" must be "bowl"')
    discount = _count(raw.get("discount"), '"discount"')
    if discount > 90:
        raise Invalid('"discount" is a percent, at most 90')
    cfg = {"kind": "bowl", "name": _pair(raw.get("name"), '"name"'), "price": _price(raw.get("price"), '"price"'),
           "discount": discount, "vat": _count(raw.get("vat"), '"vat"'),
           "free_addons": _count(raw.get("free_addons"), '"free_addons"'), "sections": [], "items": {}}
    secs = raw.get("sections")
    if not isinstance(secs, list) or [s.get("key") if isinstance(s, dict) else None for s in secs] != list(SECTIONS):
        raise Invalid('"sections" must be base, protein, addon, dressing, in that order')
    for s in secs:
        key = s["key"]
        sec = {"key": key, "name": _pair(s.get("name"), f"section {key}"), "max": _count(s.get("max"), f"{key} max"),
               "min": _count(s.get("min"), f"{key} min"), "included": _count(s.get("included"), f"{key} included"),
               "items": []}
        if sec["max"] and sec["min"] > sec["max"]:
            raise Invalid(f"{key}: min is more than max")
        if not isinstance(s.get("items"), list) or not s["items"]:
            raise Invalid(f"{key}: needs at least one item")
        for it in s["items"]:
            iid = it.get("id") if isinstance(it, dict) else None
            if not isinstance(iid, str) or not iid.strip() or len(iid) > 40:
                raise Invalid(f"{key}: every item needs a short text id")
            if iid in cfg["items"]:
                raise Invalid(f"item id {iid!r} is used twice")
            item = {"id": iid, "sec": key, "name": _pair(it.get("name"), f"item {iid}"),
                    "price": _price(it.get("price", 0), f"item {iid}"), "premium": bool(it.get("premium")),
                    "look": str(it.get("look") or iid)[:40]}
            if item["premium"] and key != "addon":
                raise Invalid(f"item {iid}: only add-ons can be premium")
            sec["items"].append(item)
            cfg["items"][iid] = item
        cfg["sections"].append(sec)
    sample = raw.get("sample")
    if sample is not None:
        try:
            cfg["sample"] = clean(cfg, sample)
        except Invalid as e:
            raise Invalid(f'"sample": {e}')
    return cfg


_cache = {}


def of(restaurant):
    """The restaurant's builder config, or None for a normal restaurant (or a broken config, which is logged)."""
    text = restaurant["builder"] if "builder" in restaurant.keys() else ""
    if not text:
        return None
    if text not in _cache:
        try:
            _cache[text] = parse(text)
        except Invalid as e:
            log.error("restaurant %s: bad builder config: %s", restaurant["id"], e)
            _cache[text] = None
    return _cache[text]


def clean(cfg, picks):
    """The app's picks -> {"base": [ids], "protein": [...], "addon": [...], "dressing": [...], "side": bool,
    "qty": {id: how many, only when more than 1}}. Unknown and repeated ids are dropped, and so is a quantity that
    isn't a whole number or is for something not picked. Section limits count kinds, not quantities. Raises Invalid
    (with a message for people) past a limit or without a base."""
    picks = picks if isinstance(picks, dict) else {}
    out = {"side": bool(picks.get("side"))}
    for sec in cfg["sections"]:
        key, got = sec["key"], picks.get(sec["key"])
        ids = [i for i in dict.fromkeys(got if isinstance(got, list) else ())
               if isinstance(i, str) and cfg["items"].get(i, {}).get("sec") == key]
        name = tr(*sec["name"])
        if sec["max"] and len(ids) > sec["max"]:
            raise Invalid(tr(f"❗ تقدر تختار {sec['max']} بس من {name}", f"❗ You can pick up to {sec['max']} from {name}"))
        if len(ids) < sec["min"]:
            raise Invalid(tr(f"❗ اختر من {name} أولاً", f"❗ Pick from {name} first"))
        out[key] = ids
    if not out["dressing"]:
        out["side"] = False
    got, out["qty"] = picks.get("qty"), {}
    picked = {i for k in SECTIONS for i in out[k]}
    for i, n in (got.items() if isinstance(got, dict) else ()):
        if i not in picked or not isinstance(n, int) or isinstance(n, bool) or n < 2:
            continue
        if n > MAX_EACH:
            raise Invalid(tr(f"❗ تقدر تاخذ {MAX_EACH} بس من {cfg['items'][i]['name'][0]}",
                             f"❗ You can have up to {MAX_EACH} of {cfg['items'][i]['name'][1]}"))
        out["qty"][i] = n
    return out


def _qty(picks, i):
    return (picks.get("qty") or {}).get(i, 1)


def quote(cfg, picks):
    """Clean picks -> {"total", "pay", "off", "costs": {id: what it adds, for all of it}}, in halalas."""
    items, costs = cfg["items"], {}
    for sec in cfg["sections"]:
        ids = picks[sec["key"]]
        units = [i for i in ids for _ in range(_qty(picks, i))]  # each one of an ingredient, in pick order
        for i in ids:
            costs[i] = 0
        if sec["key"] == "addon":
            regular = [n for n, i in enumerate(units) if not items[i]["premium"]]
            free = set(sorted(regular, key=lambda n: (-items[units[n]]["price"], n))[:cfg["free_addons"]])
        else:
            free = set(range(min(sec["included"], len(units))))
        for n, i in enumerate(units):
            if n not in free:
                costs[i] += items[i]["price"]
    total = cfg["price"] + sum(costs.values())
    pay = int((Decimal(total) * (100 - cfg["discount"]) / 100).quantize(Decimal(1), ROUND_HALF_UP))
    return {"total": total, "pay": pay, "off": total - pay, "costs": costs}


def snapshot(cfg, picks):
    """What an order line keeps of a bowl: the picks, their names and costs, and the prices, as JSON text."""
    q = quote(cfg, picks)
    chosen = [i for k in SECTIONS for i in picks[k]]
    return json.dumps({"v": 1, "name": cfg["name"], "picks": picks, "discount": cfg["discount"],
                       "total": q["total"], "pay": q["pay"],
                       "items": {i: {"name": cfg["items"][i]["name"], "sec": cfg["items"][i]["sec"],
                                     "premium": cfg["items"][i]["premium"], "qty": _qty(picks, i),
                                     "cost": q["costs"][i]} for i in chosen}},
                      ensure_ascii=False)


def describe(snap, en):
    """A bowl's snapshot -> its lines of text in English (en) or Arabic: base, protein, add-ons, sauce."""
    p, items, lang = snap["picks"], snap["items"], 1 if en else 0
    names = lambda ids: (", " if en else "، ").join(items[i]["name"][lang] + (f" ×{_qty(p, i)}" if _qty(p, i) > 1 else "")
                                                   for i in ids)
    label = {k: (e if en else a) for k, a, e in LABELS}
    out = []
    if p["base"]:
        out.append(f"{label['base']}: {names(p['base'])}" + ((" (half and half)" if en else " (نص ونص)") if len(p["base"]) > 1 else ""))
    if p["protein"]:
        out.append(f"{label['protein']}: {names(p['protein'])}")
    regular = [i for i in p["addon"] if not items[i]["premium"]]
    premium = [i for i in p["addon"] if items[i]["premium"]]
    if regular:
        out.append(f"{label['addon']}: {names(regular)}")
    if premium:
        out.append(f"{label['premium']}: {names(premium)}")
    sauce = names(p["dressing"]) + ((" (on the side)" if en else " (على جنب)") if p["side"] else "") if p["dressing"] \
        else ("none" if en else "بدون")
    out.append(f"{label['dressing']}: {sauce}")
    return out


def app_config(cfg):
    """The config for the app, in the request's language."""
    return {"name": tr(*cfg["name"]), "price": cfg["price"], "discount": cfg["discount"], "vat": cfg["vat"],
            "free_addons": cfg["free_addons"], "max_each": MAX_EACH, "sample": cfg.get("sample"),
            "sections": [{"key": s["key"], "name": tr(*s["name"]), "max": s["max"], "min": s["min"],
                          "included": s["included"],
                          "items": [{"id": i["id"], "name": tr(*i["name"]), "price": i["price"], "premium": i["premium"],
                                     "look": i["look"]} for i in s["items"]]} for s in cfg["sections"]]}


def key_of(picks):
    """The same bowl gives the same key (used to list past bowls once each)."""
    return "|".join(",".join(i + (f"x{_qty(picks, i)}" if _qty(picks, i) > 1 else "") for i in picks[k]) for k in SECTIONS) \
        + ("|side" if picks["dressing"] and picks["side"] else "")
