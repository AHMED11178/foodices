"""Menu photo -> menu text lines, with macOS Vision text recognition (bin/ocr, built from ocr.swift).

Works on the Mac only and needs no internet or key. The result is a draft for the person to review:
rows of text are matched to their prices by position, big text without a price becomes a "# section",
and long text without a price (descriptions) is left out.
"""
import asyncio
import json
import logging
import os
import re
import statistics
import tempfile

from .common import normalize, tr

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "foodbot", "ocr.swift")
BIN = os.path.join(ROOT, "bin", "ocr")

# "17 SAR", "17SAR", and how Vision tends to misread it: "175AR", "13SAA", "15SAH", "17 SR", "12 ر.س"
_TAGGED = re.compile(r"(\d{1,4}?(?:\.\d{1,2})?)\s*(?:[S5]\s?A\s?[RHABP]|SR\b|ر\.?\s?س|ريال|﷼)", re.IGNORECASE)
_BARE = re.compile(r"^\W{0,2}(\d{1,4}(?:\.\d{1,2})?)\W{0,2}$")
_KCAL = re.compile(r"\d+\s*(?:k\s?cal|cal|سعرة|سعر حراري|كالوري)", re.IGNORECASE)
_SIZES = {"صغير", "وسط", "كبير", "عادي", "دبل", "جامبو", "small", "medium", "large", "single", "double", "s", "m", "l"}
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LETTERS = re.compile(r"[A-Za-z\u0600-\u06FF]")
_SLOT = re.compile(r"[S5]\s?A\s?[R®BHP]|SAR", re.IGNORECASE)
_JUNK = re.compile(r"[®©™•*|]+")


class OcrError(Exception):
    pass


async def _binary():
    if os.path.exists(BIN) and os.path.getmtime(BIN) >= os.path.getmtime(SRC):
        return BIN
    os.makedirs(os.path.dirname(BIN), exist_ok=True)
    p = await asyncio.create_subprocess_exec("swiftc", "-O", SRC, "-o", BIN,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(p.communicate(), 180)
    if p.returncode:
        log.error("building ocr failed: %s", err.decode(errors="replace"))
        raise OcrError(tr("قراءة الصور غير متاحة على هذا الجهاز", "Reading photos isn't available on this server"))
    return BIN


async def read_image(data):
    """Image bytes -> [{t, x, y, w, h}] (top-left origin, 0..1)."""
    exe = await _binary()
    with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        p = await asyncio.create_subprocess_exec(exe, path, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(p.communicate(), 90)
    except asyncio.TimeoutError:
        raise OcrError(tr("الصورة أخذت وقت طويل، جرّب صورة أصغر", "The photo took too long, try a smaller one"))
    finally:
        os.unlink(path)
    if p.returncode:
        log.warning("ocr failed: %s", err.decode(errors="replace"))
        raise OcrError(tr("ما قدرت أقرأ الصورة، جرّب صورة أوضح", "Couldn't read the photo, try a clearer one"))
    return json.loads(out or b"[]")


def _parse(b):
    """One Vision box -> {name, prices, kcal, ...} with its position."""
    t = _JUNK.sub(" ", normalize(b["t"]))
    t = re.sub(r"(\d)\s+(?=\d)", r"\1", t)  # "1 7 SAR" -> "17 SAR"
    kcal = bool(_KCAL.search(t))
    t = _KCAL.sub(" ", t)
    prices = [m.group(1) for m in _TAGGED.finditer(t)]
    t = _TAGGED.sub(" ", t)
    if not prices and (m := _BARE.match(t)):
        prices, t = [m.group(1)], ""
    name = re.sub(r"\s+", " ", t).strip(" -–—.:,()[]")
    if not _LETTERS.search(name) or len(re.sub(r"[^A-Za-z؀-ۿ]", "", name)) < 2:
        name = ""
    return {"name": name, "prices": [p for p in prices if 0 < float(p) < 5000], "kcal": kcal, "raw": b["t"],
            "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "cx": b["x"] + b["w"] / 2, "cy": b["y"] + b["h"] / 2,
            "ar": bool(_ARABIC.search(name)), "pass": b.get("p", 0)}


def _overlap(a, b):
    ix = max(0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
    iy = max(0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
    return ix * iy / max(1e-9, min(a["w"] * a["h"], b["w"] * b["h"]))


def _merge_passes(boxes):
    """Keep the first pass, plus what the inverted pass read better: prices the first pass missed."""
    first = [b for b in boxes if b["pass"] == 0]
    for b in (b for b in boxes if b["pass"] == 1 and b["prices"]):
        hit = next((a for a in first if _overlap(a, b) > 0.4), None)
        if hit is None:
            first.append(b)
        elif not hit["prices"]:
            hit["prices"] = b["prices"]
    return first


def _fmt(p):
    v = float(p)
    return str(int(v)) if v == int(v) else f"{v:.2f}".rstrip("0")


def to_lines(raw):
    """Vision boxes -> (menu text, number of text pieces left out).

    Each price looks for its item name: on the same line to its right (lists and tables, Arabic is
    right to left) or just above it (cards, where the price sits under the name)."""
    boxes = _merge_passes([_parse(b) for b in raw])
    names = [b for b in boxes if b["name"]]
    prices = [(b, p) for b in boxes for p in b["prices"]]
    if not prices:
        return "", 0
    rotated = [b for b in names if b["h"] > 2.5 * b["w"] and len(b["name"]) > 2]

    def same_line(a, b):
        return abs(a["cy"] - b["cy"]) < max(a["h"], b["h"]) * 0.7

    # a row of size words ("صغير  كبير") labels the price columns under it, when those prices sit on
    # a line with an item name ("بيتزا: 25  39"); on a card a size word is the item's own name
    size_cols = []
    for b in names:
        if b["name"].lower() in _SIZES and not b["prices"]:
            under = [pb for pb, _ in prices if pb["y"] > b["y"] and abs(pb["cx"] - b["cx"]) < max(b["w"], pb["w"])]
            if any(same_line(n, pb) and n["cx"] > pb["cx"] and n["name"].lower() not in _SIZES
                   for pb in under for n in names):
                size_cols.append(b)
    skip = set(map(id, rotated + size_cols))
    cands = [b for b in names if id(b) not in skip and not b["kcal"] and len(b["name"].split()) <= 12]

    # every price picks the nearest name; a name keeps one price, or one per size column
    picks = []
    for pb, p in prices:
        best = None
        for n in cands:
            if n is pb:
                d = 0  # name and price read as one piece: "هوت تشوكليت 15SAR"
            elif same_line(n, pb) and n["cx"] > pb["cx"]:
                d = max(0, n["x"] - (pb["x"] + pb["w"])) * 0.5
            elif n["y"] + n["h"] <= pb["y"] + pb["h"] * 0.5 and pb["y"] - (n["y"] + n["h"]) < 0.12 \
                    and abs(n["cx"] - pb["cx"]) < max(n["w"], pb["w"]) * 0.9:
                d = (pb["y"] - n["y"] - n["h"]) * 1.5 + abs(n["cx"] - pb["cx"]) * 0.5
            else:
                continue
            d += 0 if n["ar"] else 0.04  # the Arabic name over the English one
            if best is None or d < best[0]:
                best = (d, n)
        if best:
            picks.append((best[0], best[1], pb, p))
    got = {}
    for d, n, pb, p in sorted(picks, key=lambda x: x[0]):
        label = next((c["name"] for c in size_cols if abs(c["cx"] - pb["cx"]) < max(c["w"], pb["w"]) and c["y"] < pb["y"]), None)
        mine = got.setdefault(id(n), {"box": n, "prices": []})
        if not mine["prices"] or (label and all(l != label for l, _ in mine["prices"])):
            mine["prices"].append((label, p))
    # an English twin of an Arabic name on the same item (same card or same table row) is the same item
    for k, v in list(got.items()):
        if not v["box"]["ar"] and any(o["box"]["ar"] and o["prices"] == v["prices"] for o in got.values() if o is not v):
            del got[k]
    if not got:
        return "", 0
    item_h = statistics.median(v["box"]["h"] for v in got.values())
    used = {id(v["box"]) for v in got.values()}
    priced = [v["box"] for v in got.values()]
    # a price Vision could not read still leaves a trace under a card's name: "O7 SA®", or the calories
    traces = [t for t in map(_parse, raw) if t["kcal"] or (not t["prices"] and _SLOT.search(normalize(t.get("raw", ""))))]
    others = [b for b in boxes if b["prices"] or b["name"]]

    def has_trace(c):
        """Is the first thing under this name an unreadable price or a calories line (a card)?"""
        below = [b for b in traces + others if b is not c and 0 <= b["y"] - (c["y"] + c["h"]) < 0.13
                 and abs(b["cx"] - c["cx"]) < max(b["w"], c["w"]) * 0.8]
        return bool(below) and any(min(below, key=lambda b: b["y"]) is t for t in traces)

    def is_title(c):
        if id(c) in used or not c["ar"] or len(c["name"].split()) > 4 or has_trace(c):
            return False
        under = sorted((n for n in priced if 0 <= n["y"] - (c["y"] + c["h"]) < 0.5
                        and c["x"] - 0.2 <= n["cx"] <= c["x"] + c["w"] + 0.2), key=lambda n: n["y"])[:6]
        return len(under) >= 2 and c["h"] >= statistics.median(n["h"] for n in under) * 1.15
    headers = [c for c in cands if is_title(c)]
    used |= set(map(id, headers))

    # a name split over two lines ("كريم" above "كارميل"): a short unpriced line right on top joins it
    for v in got.values():
        n = v["box"]
        up = [c for c in cands if id(c) not in used and c["ar"] and len(c["name"].split()) <= 2
              and abs(c["cx"] - n["cx"]) < max(c["w"], n["w"]) * 0.6
              and 0 <= n["y"] - (c["y"] + c["h"]) < n["h"] * 0.45 and c["h"] > n["h"] * 0.75]
        v["name"] = n["name"]
        if up:
            c = max(up, key=lambda c: c["y"])
            v["name"] = f"{c['name']} {n['name']}"
            used.add(id(c))

    def section(n):
        side = [r for r in rotated if r["y"] <= n["cy"] <= r["y"] + r["h"] and 0 < r["x"] - n["x"] < 0.45]
        if side:
            return min(side, key=lambda r: r["x"] - n["x"])
        top = [h for h in headers if h["y"] + h["h"] <= n["y"] + 0.01 and h["x"] - 0.15 <= n["cx"] <= h["x"] + h["w"] + 0.15]
        return max(top, key=lambda h: h["y"]) if top else None

    items = [(v["box"], v["name"], v["prices"]) for v in got.values()]
    # names as big as the priced ones but with no price found: probably a price Vision misread
    for c in cands:
        description = any(0 <= c["y"] - (n["y"] + n["h"]) < item_h * 0.8 and abs(c["cx"] - n["cx"]) < 0.25
                          and c["h"] < n["h"] * 0.85 for n in priced)
        if id(c) not in used and c["ar"] and not c["prices"] and len(c["name"].split()) <= 4 and not description \
                and (c["h"] >= item_h * 0.7 or has_trace(c)):
            items.append((c, c["name"], []))
            used.add(id(c))
    skipped = len([c for c in cands if id(c) not in used])

    groups = {}
    for n, name, ps in items:
        sec = section(n)
        key = (sec["y"], -sec["x"]) if sec else (-1, 0)
        groups.setdefault(key, (sec, []))[1].append((n, name, ps))
    out, seen = [], set()
    for key in sorted(groups):
        sec, rows = groups[key]
        if sec:
            out.append(f"# {sec['name'][:30]}")
        for n, name, ps in sorted(rows, key=lambda r: (round(r[0]["cy"] / 0.03), -r[0]["cx"])):
            name = re.sub(r"^\d+[.)\-]\s*", "", name)[:60]
            if name in seen and sec:  # same name in two sections ("سبانيش" hot and cold): keep both
                name = f"{name} - {sec['name']}"[:60]
            seen.add(name)
            if not ps:
                out.append(f"{name} ?")
            elif len(ps) == 1:
                out.append(f"{name} {_fmt(ps[0][1])}")
            else:
                labels = [l for l, _ in ps]
                if None in labels:
                    labels = {2: ["صغير", "كبير"], 3: ["صغير", "وسط", "كبير"]}.get(len(ps), [f"حجم {i + 1}" for i in range(len(ps))])
                out.append(f"{name}: " + "، ".join(f"{l} {_fmt(p)}" for l, (_, p) in zip(labels, ps)))
    return "\n".join(out), skipped
