"""Read a delivery app's bill from a photo or screenshot, and match it to the order's dishes.

The text comes from ocr.read_image (macOS's own text recognition, Arabic and English). The bill is
then read row by row: dishes (name, quantity, price) until the first summary row, then subtotal, delivery,
service, discount and total. Each dish on the bill is matched to the order's dishes by name (Arabic or
English, spelling differences allowed), helped by the price. The organizer checks everything before it is used.
"""
import re


# ---------- text ----------

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_CURRENCY = r"(?:ر\.?\s?س\.?|ريال|[S5]\s?A\s?[RHABP]|SR|﷼|⃁)"
_MONEY = re.compile(r"(?<![\d.,/:])([-−–(]?\s?)(\d{1,5}(?:[.,٫]\d{1,2})?)(?![\d/:])")
_QTY = [re.compile(p, re.I) for p in (r"(?<![\d.])(\d{1,2})\s?[x×X]", r"[x×X]\s?(\d{1,2})(?![\d.])", r"^\s*\(?(\d{1,2})\)?\s+(?=\D)")]
_MARK = re.compile(r"(?<![a-z])[x×]+(?![a-z])", re.I)  # a quantity sign whose number wasn't read


def plain(s):
    return (s or "").translate(_DIGITS).replace("٫", ".").replace("٬", ",")


def norm(s):
    """Arabic and English spelled the same way for comparing: no diacritics, one form of alef/yaa/taa marbuta,
    no leading "ال", lower case, letters and digits only."""
    s = plain(s).lower()
    s = re.sub(r"[ً-ٰٟـ]", "", s)
    s = s.translate(str.maketrans("أإآٱىةؤئ", "اااايهوي"))
    s = re.sub(r"[^\w\s]|_", " ", s)
    words = [re.sub(r"^(?:وال|بال|ال)(?=..)", "", w) for w in s.split()]
    return " ".join(w for w in words if w)


SUMMARY = [  # (kind, words); the first that fits a row wins, so the longer phrases come first
    ("subtotal", ["مجموع فرعي", "مجموع اصناف", "مجموع طلب", "subtotal", "sub total", "items total", "item total", "basket"]),
    ("discount", ["خصم", "تخفيض", "توفير", "عرض", "كوبون", "قسيمه", "رصيد", "discount", "promo", "voucher", "coupon", "offer", "saving", "credit", "wallet"]),
    ("delivery", ["توصيل", "delivery"]),
    ("service", ["رسوم", "خدمه", "تغليف", "طلب صغير", "service", "fee", "bag", "packaging", "small order"]),
    ("total", ["اجمالي", "مجموع", "كلي", "مستحق", "مدفوع", "total", "paid", "amount due", "grand"]),
]


def _kind(text):
    t = " " + norm(text) + " "
    if re.search(r"ضريبه|vat|tax", t) and not re.search(r"شامل|incl", t):
        return "vat"  # "الإجمالي شامل الضريبة" is the total, "ضريبة القيمة المضافة" is the tax
    for kind, words in SUMMARY:
        if any(f" {w} " in t or (len(w) > 4 and w in t) for w in words):
            return kind
    return None


def _money(text):
    """The amount on a row (halalas) and whether it is shown as negative, else None."""
    t = plain(text)
    found = []
    for m in _MONEY.finditer(t):
        num = m.group(2).replace(",", ".")
        has_cur = re.search(_CURRENCY + r"\s*$", t[:m.start(2)]) or re.match(r"\s*" + _CURRENCY, t[m.end(2):])
        if "." not in num and not has_cur:
            continue  # a plain whole number is a quantity, a size or an order number, not a price
        neg = bool(m.group(1).strip()) or bool(re.match(r"\s*-", t[m.end(2):]))
        found.append((round(float(num) * 100), neg))
    return found[-1] if found else None


def _qty(text):
    t = plain(text)
    for p in _QTY:
        m = p.search(t)
        if m and 0 < int(m.group(1)) <= 50:
            return int(m.group(1))
    return None


def _name(text):
    t = plain(text)
    for p in _QTY:
        t = p.sub(" ", t, count=1)
    t = re.sub(r"[-−]?\d+[.,]\d{1,2}", " ", t)  # the amount; other numbers (4 قطع, 330ml) are part of the name
    t = re.sub(_CURRENCY, " ", t)
    t = _MARK.sub(" ", t)
    return re.sub(r"\s+", " ", re.sub(r"[•·|:+*\-–()\[\]]", " ", t)).strip()


# ---------- rows ----------

def rows(boxes):
    """Pieces of text on the same line joined into rows, top to bottom; each row's text reads right to left
    (Arabic), with the amount column kept apart."""
    boxes = sorted((b for b in boxes if b.get("t", "").strip()), key=lambda b: b["y"] + b["h"] / 2)
    out = []
    for b in boxes:
        mid = b["y"] + b["h"] / 2
        if out and abs(out[-1]["mid"] - mid) < max(out[-1]["h"], b["h"]) * 0.6:
            r = out[-1]
            r["boxes"].append(b)
            r["mid"] = (r["mid"] + mid) / 2
            r["h"] = max(r["h"], b["h"])
        else:
            out.append({"mid": mid, "h": b["h"], "boxes": [b]})
    for r in out:
        r["boxes"].sort(key=lambda b: -(b["x"] + b["w"]))
        r["text"] = " ".join(b["t"] for b in r["boxes"])
    return out


def parse(boxes):
    """The bill: {items: [{name, details, qty (None when unread), price (the row's amount)}], subtotal, delivery,
    service, discount, vat, total} (amounts in halalas, None when not on the bill)."""
    bill = {"items": [], "subtotal": None, "delivery": None, "service": None, "discount": 0, "vat": None, "total": None}
    summary = False
    waiting = None  # a dish name whose amount is on the next row
    for r in rows(boxes):
        text = r["text"]
        m, kind = _money(text), _kind(text)
        if kind and m:
            summary = True
            amount, neg = m
            if kind == "discount":
                bill["discount"] += amount
            elif kind == "service":
                bill["service"] = (bill["service"] or 0) + amount
            elif kind == "total" or bill[kind] is None:
                bill[kind] = amount  # the last "total" on the bill is the one paid
            continue
        if kind and re.search(r"مجان|free", norm(text)):
            if kind == "delivery":
                bill["delivery"] = 0
            summary = True
            continue
        if summary:
            continue
        name, qty = _name(text), _qty(text)
        if m and not m[1]:
            if not name and waiting:
                name, qty = waiting["name"], waiting["qty"]
            elif not name and bill["items"]:  # an extra's price under its dish
                continue
            waiting = None
            if name and re.search(r"[^\d\s]", name):
                bill["items"].append({"name": name, "details": "", "qty": qty, "price": m[0]})
        elif name and re.search(r"[^\W\d_]", name):
            if waiting is None and bill["items"] and not qty:
                it = bill["items"][-1]  # a line under a dish (its size, sauce, extras)
                it["details"] = (it["details"] + " " + name).strip()
            waiting = {"name": name, "qty": qty} if qty or not bill["items"] else waiting
    return bill


# ---------- matching ----------

def _bigrams(s):
    s = s.replace(" ", "")
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def _dice(a, b):
    x, y = _bigrams(a), _bigrams(b)
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def similar(a, b):
    """0..1: how alike two dish names are (letters in common, and whole words in common)."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    wa, wb = a.split(), b.split()
    if len(wa) > len(wb):
        wa, wb = wb, wa
    common = sum(1 for w in wa if any(w == v or (len(w) > 2 and _dice(w, v) >= 0.75) for v in wb))
    words = common / len(wa)  # the shorter name's words found in the longer one
    whole = _dice(a, b)
    inside = 0.9 if (a in b or b in a) and min(len(a), len(b)) >= 4 else 0.0
    return max(whole, words * 0.92 if common else 0.0, inside)


def same_dish(a, b):
    """0..1, strict: the two names as a whole are the same dish (for sharing a photo), not one inside the other."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a.replace(" ", "") == b.replace(" ", ""):
        return 1.0
    wa, wb = a.split(), b.split()
    common = sum(1 for w in wa if any(w == v or (len(w) > 2 and _dice(w, v) >= 0.8) for v in wb))
    return max(_dice(a, b), common / max(len(wa), len(wb)))


def _unit(item, qty):
    return round(item["price"] / qty) if qty else item["price"]


def match(bill, groups):
    """Pair the bill's dishes with the order's dishes.
    groups: [{key, names: [ways to write it], qty, unit}] -> {key: [bill item indexes]}, and the
    quantity each bill item is taken to be (read from the bill, else the order's)."""
    items = bill["items"]
    scores = []
    for i, it in enumerate(items):
        label = f"{it['name']} {it['details']}".strip()
        for g in groups:
            s = max(max(similar(it["name"], n), similar(label, n)) for n in g["names"])
            qty = it["qty"] or g["qty"]
            if g["unit"] and abs(_unit(it, qty) - g["unit"]) <= max(50, g["unit"] * 0.02):
                s += 0.15  # the same price: very likely the same dish
            if it["qty"] and it["qty"] == g["qty"]:
                s += 0.05
            scores.append((s, i, g["key"]))
    scores.sort(key=lambda x: -x[0])
    pairs, used, qty_of, sure = {}, set(), {}, {}
    left = {g["key"]: g["qty"] for g in groups}
    for s, i, key in scores:
        if i in used or s < 0.5:
            continue
        it = items[i]
        q = it["qty"] or left[key]
        if key in pairs and (s < 0.7 or q > left[key]):
            continue  # a second bill row for a dish already found: only when clearly the same and still wanted
        if q <= 0:
            continue
        pairs.setdefault(key, []).append(i)
        used.add(i)
        qty_of[i] = q
        left[key] -= q
        sure[i] = s >= 0.7
    # one dish left on each side: they are each other
    rest_i = [i for i in range(len(items)) if i not in used]
    rest_g = [g for g in groups if g["key"] not in pairs]
    if len(rest_i) == 1 and len(rest_g) == 1:
        i, g = rest_i[0], rest_g[0]
        pairs[g["key"]] = [i]
        qty_of[i] = items[i]["qty"] or g["qty"]
        sure[i] = False
    return pairs, qty_of, sure
