"""Restaurant offers read from public Telegram channels, without an account or an API key.

Every public channel has a web page, t.me/s/<name>, with its latest ~20 posts. Every 15 minutes the bot reads
the new posts and keeps the ones about food: a restaurant on our list, a delivery app or a food word, and
not Amazon, pharmacies, shoes and the like. From each it takes the restaurant, the discount, the code, the
conditions and the end time with plain text rules. A post listing several offers (lines starting with ▪️)
becomes several offers, and the same offer posted in several channels is kept once.
"""
import json
import logging
import re
from datetime import datetime, timedelta
from html import unescape

from . import config, db

log = logging.getLogger(__name__)

DEFAULT_CHANNELS = [("restoffers", "عروض المطاعم"), ("strongoffers", "قناص العروض"), ("saudioffers0", "أعرف توفر")]
FIRST_LOOK = 2 * 86400     # a channel's first read keeps offers from the last 2 days
DEFAULT_LIFE = 2 * 86400   # an offer without an end date is hidden after 2 days
SAME_OFFER = 3 * 86400     # the same restaurant and code within 3 days is the same offer
REPORTS_TO_HIDE = 2

# delivery apps, as written in posts -> key (PLATFORMS keys where we have them)
APPS = [("هنقرستيشن", "hungerstation"), ("هنقر", "hungerstation"), ("جاهز", "jahez"), ("كيتا", "keeta"),
        ("تويو", "toyou"), ("لوكيت", "locate"), ("مرسول", "mrsool"), ("ذا شفز", "thechefz"),
        ("شفز", "thechefz"), ("نينجا", "ninja")]
APP_NAMES = {"hungerstation": "هنقرستيشن", "jahez": "جاهز", "keeta": "كيتا", "toyou": "تويو", "locate": "لوكيت",
             "mrsool": "مرسول", "thechefz": "ذا شفز", "ninja": "نينجا"}
APP_NAMES_EN = {"mrsool": "Mrsool", "thechefz": "The Chefz"}  # the rest are in service.PLATFORMS_EN
FOOD = ("مطعم", "مطاعم", "بيتزا", "برجر", "برقر", "شاورما", "بروستد", "دجاج", "فراخ", "كافيه", "كافيهات", "كوفي",
        "قهوة", "ساندويتش", "سندويتش", "وجبة", "وجبات", "كبسة", "مندي", "بخاري", "مشويات", "سوشي", "باستا",
        "فلافل", "فطور", "غداء", "عشاء", "دونات", "حلويات", "كيك", "ايسكريم", "آيس كريم", "مخبوزات", "معجنات",
        "بوكس", "كومبو", "سلطة", "سلطات", "ستيك", "شاي")
NOT_FOOD = ("أمازون", "امازون", "amazon", "ترينديول", "trendyol", "ty.gl", "نون", "noon", "شي ان", "shein",
            "صيدلية", "صيدليه", "بنك", "مصرف", "احذية", "احذيه", "أحذية", "عطر", "عطور", "مكياج", "طيران",
            "فندق", "فنادق", "سينما", "ملابس", "اكسسوارات", "إكسسوارات", "اكسبريس", "تموينات", "سوبر ماركت",
            "ماركت", "برايم", "اشتراك", "شحن")
GENERIC_NAMES = {"البقاله", "بقاله"}  # restaurants on our list whose name is a common word

MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "أبريل": 4, "مايو": 5, "يونيو": 6, "يوليو": 7,
          "اغسطس": 8, "أغسطس": 8, "سبتمبر": 9, "اكتوبر": 10, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️​-‏⁦-⁩〰]+")


def norm(s):
    """For comparing Arabic names: no diacritics or tatweel, one form of alef / ta marbuta / ya."""
    s = re.sub("[ً-ْـ]", "", s or "").lower()
    s = re.sub("[أإآ]", "ا", s).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"\s+", " ", s).strip()


def has_word(text, word):
    return re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", text) is not None


# ---------- reading a channel page ----------

def parse_page(page):
    """t.me/s/<channel> HTML -> (channel title, [{"id", "text", "codes", "photo", "at"}]) oldest first."""
    t = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    title = unescape(t.group(1)) if t else ""
    posts = []
    for chunk in page.split('<div class="tgme_widget_message_wrap')[1:]:
        m = re.search(r'data-post="[^/"]+/(\d+)"', chunk)
        body = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', chunk, re.S)
        when = re.search(r'<time datetime="([^"]+)"', chunk)
        if not m or not body or not when:
            continue
        raw = body.group(1)
        codes = [unescape(re.sub("<[^>]+>", "", c)).strip() for c in re.findall(r"<code>(.*?)</code>", raw, re.S)]
        text = re.sub(r"<br\s*/?>", "\n", raw)
        text = re.sub(r'<i class="emoji"[^>]*><b>(.*?)</b></i>', r"\1", text)
        text = unescape(re.sub("<[^>]+>", "", text))
        photo = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", chunk)
        posts.append({"id": int(m.group(1)), "text": text.translate(DIGITS), "codes": codes,
                      "photo": photo.group(1) if photo else "",
                      "at": int(datetime.fromisoformat(when.group(1)).timestamp())})
    return title, sorted(posts, key=lambda p: p["id"])


async def fetch(channel):
    import httpx
    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (Macintosh) foodices-offers"}) as c:
        r = await c.get(f"https://t.me/s/{channel}")
        r.raise_for_status()
        return r.text


# ---------- understanding a post ----------

def clean_line(line):
    return re.sub(r"\s+", " ", EMOJI.sub(" ", line)).strip(" -–—:|•▪▫◾◽🔸🔹*")


def lines_of(text):
    return [clean_line(x) for x in text.split("\n") if clean_line(x)]


def split_post(text):
    """-> (header, [parts]). A post listing offers on lines that start with ▪️ is split there; the
    "discussion group" list some channels add at the end is about other posts, so it is dropped."""
    text = re.split(r"\n[^\n]*قروب النقاشات", text)[0]
    pieces = re.split(r"\n\s*▪️?", "\n" + text)
    header, parts = pieces[0].strip(), [p.strip() for p in pieces[1:] if p.strip()]
    useful = [p for p in parts if not re.match(r"^(رابط|للاشتراك|للوصول|للتواصل)", clean_line(p.split("\n")[0]))]
    if len(useful) < 2:
        return "", [text.strip()]
    return header, useful


DEALISH = re.compile(r"\d|خصم|كاش ?باك|مجان|رصيد|عرض|كود|اشتر|ريال")


def is_dealish(line):
    """A line that states a deal ("خصم 30%", "كاش باك 15 ريال") rather than naming a place."""
    return bool(re.search(r"\d|خصم|كاش ?باك|مجان|رصيد", line))


def title_name(line):
    """"🟩 تطبيق جاهز" -> "جاهز", "عرض مطاعم شرمب نيشن" -> "شرمب نيشن"."""
    s = clean_line(line)
    s = re.sub(r"^(?:(?:عروض|عرض|أكواد|اكواد|كود خصم|كود|كوبون|تطبيق|مطاعم|مطعم|كافيه|كافيهات|مقهى)\s+)+(?=\S)", "", s)
    return s.strip()[:50]


def find_apps(text):
    t = norm(text)
    found = []
    for word, key in APPS:
        if has_word(t, norm(word)) and key not in found:
            found.append(key)
    return found


def find_restaurant(text, rests):
    t = norm(text)
    best = None
    for r in rests:
        n = norm(r["name"])
        if len(n) >= 3 and n not in GENERIC_NAMES and has_word(t, n) and (not best or len(n) > len(norm(best["name"]))):
            best = r
    return best


def is_food(text, rest, apps):
    t = norm(text)
    if rest or apps:
        return True
    if any(norm(w) in t for w in NOT_FOOD):
        return False
    return any(has_word(t, norm(w)) for w in FOOD)


def find_codes(text, tagged):
    out = []
    for c in tagged:
        if re.fullmatch(r"[A-Za-z0-9_-]{3,24}", c) and re.search("[A-Za-z]", c) and c in text and c not in out:
            out.append(c)
    for m in re.finditer(r"(?:الكود|كود|رمز الكود|كوبون|🎟)[^\nA-Za-z]{0,20}?([A-Za-z][A-Za-z0-9]{2,23}|[0-9]+[A-Za-z][A-Za-z0-9]*)", text):
        c = m.group(1)
        if c.upper() not in ("STC", "BANK", "PRIME") and c not in out:
            out.append(c)
    return out


def money_after(pattern, text):
    m = re.search(pattern, text)
    return int(m.group(1)) * 100 if m else None


def headline_of(text):
    """The deal in a few words, and the percent / amount off when there is one."""
    flat = text.replace("\n", " ")
    pct = [int(x) for x in re.findall(r"(\d{1,3})\s*[%٪]", flat) if 5 <= int(x) <= 100]
    m = re.search(r"(خصم|كاش ?باك)\s*(\d{1,3})\s*[%٪]", flat)
    if m:
        return f"{'خصم' if m.group(1) == 'خصم' else 'كاش باك'} {m.group(2)}%", int(m.group(2)), None
    m = re.search(r"(خصم|كاش ?باك|رصيد(?: مجاني)?)\s*(\d{1,4})\s*(?:ريال|ر\.?\s?س)", flat)
    if m:
        word = "خصم" if m.group(1) == "خصم" else "كاش باك" if "كاش" in m.group(1) else "رصيد مجاني"
        return f"{word} {m.group(2)} ريال", None, int(m.group(2)) * 100
    if pct and "خصم" in flat:
        return f"خصم {max(pct)}%", max(pct), None
    for line in lines_of(text):
        if re.search(r"بـ\s*\d+|\d\s*\+\s*\d|اشتر|مجان|ريال|خصم|كاش ?باك", line):
            return line[:70], max(pct) if pct else None, None
    return "", (max(pct) if pct else None), None


# the few shapes headline_of() writes, in English (anything else is a line from the post and stays as posted)
HEADLINES_EN = [
    (re.compile(r"^خصم (\d+)%$"), "{}% off"), (re.compile(r"^كاش باك (\d+)%$"), "{}% cashback"),
    (re.compile(r"^خصم (\d+) ريال$"), "{} SAR off"), (re.compile(r"^كاش باك (\d+) ريال$"), "{} SAR cashback"),
    (re.compile(r"^رصيد مجاني (\d+) ريال$"), "{} SAR free credit"),
]


def headline_en(h):
    if h == "عرض — التفاصيل في البوست":
        return "Offer — details in the post"
    for pat, en in HEADLINES_EN:
        m = pat.match(h)
        if m:
            return en.format(m.group(1))
    return h


def end_of_day(ts):
    d = datetime.fromtimestamp(ts, config.TZ)
    return int(d.replace(hour=23, minute=59, second=0, microsecond=0).timestamp())


def expiry_of(text, posted):
    """When the offer ends, from "لمدة ساعة", "اليوم فقط", "حتى 30 نوفمبر", "9/11/2026"; else 2 days."""
    t = norm(text.replace("\n", " "))
    m = re.search(r"لمد[ةه]\s*\W?\s*(\d+)?\s*\W?\s*ساع(?:ه|ات|تين)", t)
    if m:
        hours = int(m.group(1)) if m.group(1) else 2 if "ساعتين" in t else 1
        return posted + hours * 3600
    m = re.search(r"لمد[ةه]\s*(\d+)\s*(?:يوم|ايام)", t)
    if m:
        return end_of_day(posted + (int(m.group(1)) - 1) * 86400)
    if re.search(r"اليوم فقط|لليوم فقط|ينتهي اليوم", t):
        return end_of_day(posted)
    base = datetime.fromtimestamp(posted, config.TZ)
    ends = []
    for d, mon, y in re.findall(r"(\d{1,2})/(\d{1,2})/(\d{4})", t):
        try:
            ends.append(datetime(int(y), int(mon), int(d), 23, 59, tzinfo=config.TZ))
        except ValueError:
            pass
    months = "|".join(norm(k) for k in MONTHS)
    for d, mon in re.findall(rf"(?:حتي|الي|لغايه|ينتهي|نهايه|-)\s*(?:تاريخ\s*)?(\d{{1,2}})\s*({months})", t):
        month = next(v for k, v in MONTHS.items() if norm(k) == mon)
        try:
            end = datetime(base.year, month, int(d), 23, 59, tzinfo=config.TZ)
        except ValueError:
            continue
        if end < base - timedelta(days=30):
            end = end.replace(year=base.year + 1)
        ends.append(end)
    if ends:
        return int(max(ends).timestamp())
    return posted + DEFAULT_LIFE


def ended(text):
    return bool(re.search(r"(^|\n)\s*\W*\s*(انتهى|انتهي|انتهت|منتهي)", text[:80])) or "🔴 انتهى" in text or "انتهى 🔴" in text


def parse_offer(text, codes=(), rests=(), header="", manual=False):
    """One offer's text -> its fields, or None when it is not a food offer we can use."""
    body = lines_of(text)
    if not body:
        return None
    head_lines = lines_of(header)
    first = body[0]
    # a title that names a place ("تطبيق جاهز") decides the restaurant; a deal line looks further
    named = not is_dealish(first) and title_name(first)
    rest = find_restaurant(first, rests) if named else \
        find_restaurant(header, rests) if header else find_restaurant(text, rests)
    apps = find_apps(text + "\n" + header)
    whole = header + "\n" + text
    if not manual and not is_food(whole, rest, apps):
        return None
    headline, pct, amount = headline_of(text)
    found = find_codes(text, codes)
    vague = not headline and not found
    if vague and not manual and not re.search(r"عرض", first + " " + header):
        return None
    if named:
        name = title_name(first)
        if rest and norm(rest["name"]) in norm(first):
            name = rest["name"]
    elif rest:
        name = rest["name"]
    elif apps:
        name = APP_NAMES[apps[0]]
    elif head_lines and title_name(head_lines[0]):
        name = title_name(head_lines[0])
    else:
        name = first[:50]
    if header and is_dealish(first) and head_lines and not rest:
        name = title_name(head_lines[0]) or name   # "▪️ كاش باك 15 ريال" under "أكواد تطبيق ذا شفز"
    if not headline:
        headline = "عرض — التفاصيل في البوست" if vague else ""
    flat = whole.replace("\n", " ")
    return {"name": name, "headline": headline, "pct": pct, "amount": amount, "code": " ".join(found[:4]),
            "min_order": money_after(r"(?:حد|الحد)\s*(?:ال)?[أا]دن[ىي](?:\s*لل?طلب)?\s*:?\s*(\d+)", flat)
                         or money_after(r"(?:طلبات|للطلبات|الطلب)\s*فوق\s*(\d+)", flat),
            "max_off": money_after(r"(?:حد|بحد)\s*(?:ال)?[أا]قص[ىي](?:\s*لل?خصم)?\s*:?\s*(\d+)", flat),
            "apps": ",".join(apps), "restaurant_id": rest["id"] if rest else None, "vague": int(vague),
            "text": (("\n".join(head_lines[:1]) + "\n") if header else "") + re.sub(r"\n\s*\n+", "\n", text.strip())[:1500]}


def offer_key(o):
    deal = o["code"].split(" ")[0] if o["code"] else str(o["pct"] or (o["amount"] or "") or norm(o["headline"])[:20])
    return f"{norm(o['name'])}|{deal.upper()}"


def offers_in_post(post, rests):
    header, parts = split_post(post["text"])
    out = []
    for i, part in enumerate(parts):
        o = parse_offer(part, post["codes"], rests, header)
        if o:
            o["part"] = i
            out.append(o)
    return out


# ---------- keeping them ----------

def ensure_channels():
    if not db.offer_channels(active_only=False):
        for name, title in DEFAULT_CHANNELS:
            db.add_offer_channel(name, title, None)


def source_of(channel, title, post):
    return {"channel": channel, "title": title, "post": post}


def store(o, channel, title, post):
    """Save an offer, or add this post as one more source of the same offer. -> new offer id or None."""
    o["expires_at"] = o.get("expires_at") or expiry_of(o["text"], o["posted_at"])
    o["key"] = offer_key(o)
    same = db.offer_by_key(o["key"], o["posted_at"] - SAME_OFFER)
    src = source_of(channel, title, post)
    if same:
        sources = json.loads(same["sources"])
        if src not in sources:
            db.set_offer_sources(same["id"], json.dumps(sources + [src], ensure_ascii=False), o["expires_at"])
        return None
    o.update(channel=channel, post=post, sources=json.dumps([src] if channel else [], ensure_ascii=False),
             status="active" if o["expires_at"] > db.now() else "ended")
    return db.add_offer(o)


async def read_channel(ch, page=None):
    """Read one channel's new posts. -> how many new offers. A channel's first read keeps the last 2 days."""
    page = page if page is not None else await fetch(ch["name"])
    title, posts = parse_page(page)
    rests = db.list_restaurants()
    first = not ch["last_post"]
    new = 0
    for p in posts:
        if p["id"] <= ch["last_post"]:
            if ended(p["text"]):  # the channel edited the post to say the offer is over
                for o in db.offers_of_post(ch["name"], p["id"]):
                    if o["status"] == "active":
                        db.set_offer_status(o["id"], "ended")
            continue
        if first and p["at"] < db.now() - FIRST_LOOK:
            continue
        over = ended(p["text"])
        for o in offers_in_post(p, rests):
            o.update(posted_at=p["at"], photo=p["photo"] if len(split_post(p["text"])[1]) == 1 else "")
            if over:
                o["expires_at"] = min(p["at"] + 60, db.now())
            if store(o, ch["name"], title or ch["title"], p["id"]):
                new += 1
    db.set_channel_seen(ch["name"], max([p["id"] for p in posts] + [ch["last_post"]]), title or None)
    return new


async def refresh():
    """Every 15 minutes: read every channel and end what's over."""
    ensure_channels()
    for ch in db.offer_channels():
        try:
            await read_channel(ch)
        except Exception as e:
            log.warning("offers: could not read %s: %s", ch["name"], e)
    db.expire_offers()


# ---------- for the app ----------

TELEGRAM_LINE = re.compile(r"t\.me/|telegram|تي?ليجرام|قنا[ةه]|@\w|مشارك[ةه] العرض|تابعونا|انضم", re.I)


def shown_text(text):
    """The offer as posted, minus any line pointing back to Telegram (channel links, @handles, "join our channel")."""
    return "\n".join(l for l in text.split("\n") if not TELEGRAM_LINE.search(l)).strip()


def offer_json(o, reports=(), uid=None, names=None):
    """`names`: {restaurant id: name in the app's language}, for offers matched to one of our restaurants.
    The offer's own text stays as the channel posted it (Arabic)."""
    from .common import lang
    from .service import platforms
    apps = [k for k in o["apps"].split(",") if k]
    others = APP_NAMES_EN if lang() == "en" else APP_NAMES
    return {"id": o["id"], "name": (names or {}).get(o["restaurant_id"]) or o["name"],
            "headline": headline_en(o["headline"]) if lang() == "en" else o["headline"], "pct": o["pct"], "amount": o["amount"],
            "codes": o["code"].split(" ") if o["code"] else [], "min": o["min_order"], "max": o["max_off"],
            "apps": [{"key": k, "name": platforms().get(k) or others.get(k) or APP_NAMES.get(k, k)} for k in apps],
            "restaurant_id": o["restaurant_id"], "text": shown_text(o["text"]), "vague": bool(o["vague"]),
            "posted_at": o["posted_at"], "expires_at": o["expires_at"], "status": o["status"],
            "manual_by": o["manual_by"], "reports": len(reports), "reported": uid in {r["user_id"] for r in reports}}


def rank(o):
    """Our restaurants first, then the biggest discounts, then the newest."""
    return (not o["restaurant_id"], o["vague"], -(o["pct"] or 0), -o["posted_at"])


def listing(uid):
    db.expire_offers()
    rows = sorted(db.active_offers(), key=rank)
    reports = {}
    for r in db.offer_reports([o["id"] for o in rows]):
        reports.setdefault(r["offer_id"], []).append(r)
    from .common import lang, loc
    names = {r["id"]: loc(r, "name") for r in db.list_restaurants()} if lang() == "en" else None
    return [offer_json(o, reports.get(o["id"], ()), uid, names) for o in rows]


def best_by_restaurant():
    """{restaurant id: its best active offer} for badges on restaurant cards and orders."""
    from .common import lang
    out = {}
    for o in sorted((o for o in db.active_offers() if o["restaurant_id"]), key=rank):
        if o["expires_at"] > db.now():
            out.setdefault(o["restaurant_id"], {"id": o["id"], "headline": headline_en(o["headline"]) if lang() == "en" else o["headline"], "pct": o["pct"],
                                                "codes": o["code"].split(" ") if o["code"] else [],
                                                "expires_at": o["expires_at"]})
    return out
