"""Restaurants where people build their dish instead of picking one: a bowl, a salad, any dish made of sections
(a base, proteins, add-ons, sauces...), priced by the restaurant's own rules.

A restaurant has builders when restaurants.builder holds a config (JSON, set with scripts/set_builder.py): one
builder, or a list of them, each with its own "id" (menus/example-bowl.json and example-salad.json show the format).
A built dish on an order line keeps its picks in lines.options, with a snapshot of the names and prices picked, so a
later menu change never rewrites past orders.

Each section of a builder says, in its config: how many kinds can be picked (min, max), how many of it the price
includes ("free"), the most of one item ("max_each") and how the app draws it ("draw"). Each one of an item counts as
a pick for the price. A section's free ones go to the priciest ones picked in it, so the order you tap them in never
changes the total; premium items never take a free one. The whole total then gets `discount` percent off; that is
what the person pays.
"""
import json
import logging
import re
from decimal import ROUND_HALF_UP, Decimal

from .common import tr

log = logging.getLogger(__name__)

DEFAULT_ID = "bowl"  # a config with one builder and no id, and every dish saved before builders had ids
MAX_EACH = 5  # the most of one item in a dish
DRAWS = ("rice", "leaves", "pieces", "sauce")  # how the app draws a section (webapp/bowl.js)
RESERVED = ("side", "qty", "builder")  # names in a dish's picks that aren't sections
PREMIUM = ("إضافات مميزة", "Premium add-ons")  # how premium items are listed on a line
# how a bowl saved before sections had names in it is described: (key, Arabic, English)
LABELS = (("base", "الرز", "Base"), ("protein", "البروتين", "Protein"), ("addon", "الإضافات", "Add-ons"),
          ("premium", PREMIUM[0], PREMIUM[1]), ("dressing", "الصوص", "Sauce"))
_ID = re.compile(r"^[a-z][a-z0-9_-]{0,19}$")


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
    """Config JSON (one builder, or a list of them) -> the builders, checked and with prices in halalas.
    Raises Invalid with what is wrong; one broken builder makes the whole config invalid."""
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise Invalid(f"not valid JSON: {e}")
    many = isinstance(raw, list)
    if many and not raw:
        raise Invalid("needs at least one builder")
    out = []
    for n, one in enumerate(raw if many else [raw]):
        try:
            cfg = _parse_one(one, many)
        except Invalid as e:
            raise Invalid(f"builder {n + 1}: {e}" if many else str(e))
        if any(c["id"] == cfg["id"] for c in out):
            raise Invalid(f"builder id {cfg['id']!r} is used twice")
        out.append(cfg)
    return out


def _parse_one(raw, need_id):
    if not isinstance(raw, dict) or raw.get("kind") != "bowl":
        raise Invalid('"kind" must be "bowl"')
    bid = raw.get("id")
    if bid is None and need_id:
        raise Invalid('every builder in a list needs an "id"')
    bid = DEFAULT_ID if bid is None else bid
    if not isinstance(bid, str) or not _ID.match(bid):
        raise Invalid('"id" must be a short lowercase name, like "salad"')
    discount = _count(raw.get("discount"), '"discount"')
    if discount > 90:
        raise Invalid('"discount" is a percent, at most 90')
    emoji = raw.get("emoji", "🥗")
    if not isinstance(emoji, str) or not 0 < len(emoji) <= 8:
        raise Invalid('"emoji" must be one emoji')
    cfg = {"kind": "bowl", "id": bid, "name": _pair(raw.get("name"), '"name"'), "price": _price(raw.get("price"), '"price"'),
           "discount": discount, "vat": _count(raw.get("vat"), '"vat"'),
           "noun": _pair(raw.get("noun", ["بول", "bowl"]), '"noun"'), "emoji": emoji,
           "includes": _pair(raw["includes"], '"includes"') if raw.get("includes") is not None else None,
           "sections": [], "items": {}}
    secs = raw.get("sections")
    if not isinstance(secs, list) or not secs:
        raise Invalid('"sections" needs at least one section')
    for s in secs:
        key = s.get("key") if isinstance(s, dict) else None
        if not isinstance(key, str) or not _ID.match(key) or key in RESERVED:
            raise Invalid(f"section key {key!r}: needs a short lowercase name (not side, qty or builder)")
        if any(x["key"] == key for x in cfg["sections"]):
            raise Invalid(f"section key {key!r} is used twice")
        if "free" in s:
            free = s["free"]
        elif key == "addon" and "free_addons" in raw:  # configs from before sections had their own free count
            free = raw["free_addons"]
        else:
            free = s.get("included")
        draw = s.get("draw") or {"base": "rice", "dressing": "sauce"}.get(key, "pieces")
        if draw not in DRAWS:
            raise Invalid(f"{key}: draw must be one of {', '.join(DRAWS)}")
        sec = {"key": key, "name": _pair(s.get("name"), f"section {key}"), "max": _count(s.get("max"), f"{key} max"),
               "min": _count(s.get("min"), f"{key} min"), "free": _count(free, f"{key} free"),
               "max_each": _count(s.get("max_each"), f"{key} max_each", MAX_EACH), "draw": draw, "items": []}
        if sec["max"] and sec["min"] > sec["max"]:
            raise Invalid(f"{key}: min is more than max")
        if not 1 <= sec["max_each"] <= MAX_EACH:
            raise Invalid(f"{key}: max_each is from 1 to {MAX_EACH}")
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
            if item["premium"] and draw not in ("pieces", "leaves"):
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


def builders(restaurant):
    """The restaurant's builders, in the config's order: [] for a normal restaurant (or a broken config, which is
    logged)."""
    text = restaurant["builder"] if "builder" in restaurant.keys() else ""
    if not text:
        return []
    if text not in _cache:
        try:
            _cache[text] = parse(text)
        except Invalid as e:
            log.error("restaurant %s: bad builder config: %s", restaurant["id"], e)
            _cache[text] = []
    return _cache[text]


def of(restaurant, bid=None):
    """The restaurant's builder with this id (the first one when bid is None), or None."""
    cfgs = builders(restaurant)
    if bid is None:
        return cfgs[0] if cfgs else None
    return next((c for c in cfgs if c["id"] == bid), None)


def builder_of(snap):
    """The id of the builder a saved dish was made with (DEFAULT_ID for one saved before builders had ids)."""
    return snap.get("builder") or DEFAULT_ID


def for_snapshot(restaurant, snap):
    """The restaurant's builder a saved dish was made with, or None if it is gone. A dish saved before builders had
    ids is a bowl: the builder called DEFAULT_ID, else the first one (the one apps from then show)."""
    if snap.get("builder"):
        return of(restaurant, snap["builder"])
    return of(restaurant, DEFAULT_ID) or of(restaurant)


def _section(cfg, key):
    return next(s for s in cfg["sections"] if s["key"] == key)


def clean(cfg, picks):
    """The app's picks -> {"side": bool, <section key>: [ids], ..., "qty": {id: how many, only when more than 1}}.
    Unknown and repeated ids are dropped, and so is a quantity that isn't a whole number or is for something not
    picked. Section limits count kinds, not quantities. Raises Invalid (with a message for people) past a limit or
    without what a section needs."""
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
    if not any(out[s["key"]] for s in cfg["sections"] if s["draw"] == "sauce"):
        out["side"] = False
    got, out["qty"] = picks.get("qty"), {}
    for i, n in (got.items() if isinstance(got, dict) else ()):
        it = cfg["items"].get(i)
        if not it or i not in out[it["sec"]] or not isinstance(n, int) or isinstance(n, bool) or n < 2:
            continue
        most = _section(cfg, it["sec"])["max_each"]
        if n > most:
            raise Invalid(tr(f"❗ {it['name'][0]} ينطلب مرة وحدة بس", f"❗ {it['name'][1]} can only be picked once") if most == 1
                          else tr(f"❗ تقدر تاخذ {most} بس من {it['name'][0]}", f"❗ You can have up to {most} of {it['name'][1]}"))
        out["qty"][i] = n
    return out


def _qty(picks, i):
    return (picks.get("qty") or {}).get(i, 1)


def quote(cfg, picks):
    """Clean picks -> {"total", "pay", "off", "costs": {id: what it adds, for all of it}}, in halalas."""
    items, costs = cfg["items"], {}
    for sec in cfg["sections"]:
        ids = picks[sec["key"]]
        units = [i for i in ids for _ in range(_qty(picks, i))]  # each one of an item, in pick order
        for i in ids:
            costs[i] = 0
        can = [n for n, i in enumerate(units) if not items[i]["premium"]]
        free = set(sorted(can, key=lambda n: (-items[units[n]]["price"], n))[:sec["free"]])
        for n, i in enumerate(units):
            if n not in free:
                costs[i] += items[i]["price"]
    total = cfg["price"] + sum(costs.values())
    pay = int((Decimal(total) * (100 - cfg["discount"]) / 100).quantize(Decimal(1), ROUND_HALF_UP))
    return {"total": total, "pay": pay, "off": total - pay, "costs": costs}


def snapshot(cfg, picks):
    """What an order line keeps of a built dish: its builder and sections, the picks, their names and costs, and the
    prices, as JSON text."""
    q = quote(cfg, picks)
    chosen = [i for s in cfg["sections"] for i in picks[s["key"]]]
    return json.dumps({"v": 2, "builder": cfg["id"], "name": cfg["name"],
                       "sections": [[s["key"], s["name"], s["draw"]] for s in cfg["sections"]],
                       "picks": picks, "discount": cfg["discount"], "total": q["total"], "pay": q["pay"],
                       "items": {i: {"name": cfg["items"][i]["name"], "sec": cfg["items"][i]["sec"],
                                     "premium": cfg["items"][i]["premium"], "qty": _qty(picks, i),
                                     "cost": q["costs"][i]} for i in chosen}},
                      ensure_ascii=False)


def describe(snap, en):
    """A built dish's snapshot -> its lines of text in English (en) or Arabic, a line per section picked from (the
    sauce's always, "none" when there is none)."""
    if "sections" not in snap:
        return _describe_old(snap, en)
    p, items, lang = snap["picks"], snap["items"], 1 if en else 0
    names = lambda ids: (", " if en else "، ").join(items[i]["name"][lang] + (f" ×{_qty(p, i)}" if _qty(p, i) > 1 else "")
                                                   for i in ids)
    out = []
    for key, name, draw in snap["sections"]:
        ids = p.get(key) or []
        if draw == "sauce":
            out.append(f"{name[lang]}: " + (names(ids) + ((" (on the side)" if en else " (على جنب)") if p.get("side") else "")
                                             if ids else ("none" if en else "بدون")))
            continue
        regular = [i for i in ids if not items[i]["premium"]]
        premium = [i for i in ids if items[i]["premium"]]
        if regular:
            half = ((" (half and half)" if en else " (نص ونص)") if draw == "rice" and len(ids) > 1 else "")
            out.append(f"{name[lang]}: {names(regular)}{half}")
        if premium:
            out.append(f"{PREMIUM[lang]}: {names(premium)}")
    return out


def _describe_old(snap, en):
    """A bowl saved before snapshots named their sections: base, protein, add-ons, sauce."""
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
    """The config for the app, in the request's language. `free_addons` and each section's `included` are for apps
    from before sections had their own free count."""
    addon = next((s for s in cfg["sections"] if s["key"] == "addon"), None)
    return {"id": cfg["id"], "name": tr(*cfg["name"]), "noun": tr(*cfg["noun"]), "emoji": cfg["emoji"],
            "includes": tr(*cfg["includes"]) if cfg["includes"] else "", "price": cfg["price"],
            "discount": cfg["discount"], "vat": cfg["vat"], "free_addons": addon["free"] if addon else 0,
            "max_each": MAX_EACH, "sample": cfg.get("sample"),
            "sections": [{"key": s["key"], "name": tr(*s["name"]), "max": s["max"], "min": s["min"], "free": s["free"],
                          "included": s["free"], "max_each": s["max_each"], "draw": s["draw"],
                          "items": [{"id": i["id"], "name": tr(*i["name"]), "price": i["price"], "premium": i["premium"],
                                     "look": i["look"]} for i in s["items"]]} for s in cfg["sections"]]}


def key_of(picks):
    """The same dish gives the same key (used to list past dishes once each)."""
    return "|".join(",".join(i + (f"x{_qty(picks, i)}" if _qty(picks, i) > 1 else "") for i in picks[k])
                    for k in picks if k not in ("side", "qty")) + ("|side" if picks.get("side") else "")
