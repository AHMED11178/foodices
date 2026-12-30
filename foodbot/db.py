"""SQLite storage. Money is stored as integer halalas (1 SAR = 100)."""
import os
import sqlite3
import sys
import tempfile
import time

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT);
CREATE TABLE IF NOT EXISTS restaurants(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
    created_by INTEGER, created_at INTEGER, active INTEGER NOT NULL DEFAULT 1,
    shared INTEGER NOT NULL DEFAULT 0, category TEXT NOT NULL DEFAULT '');
-- shared = headcount restaurant: people just pick an item, the final bill total is split equally
-- category = food type used by /vote (برجر, شاورما, ...)
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY AUTOINCREMENT, restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
    name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS variants(
    id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL REFERENCES items(id),
    name TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
-- status: open -> locked (add-cutoff passed) -> closed (close time passed) -> finalized | cancelled
-- A split (kind='split', a bill paid outside the app) is born finalized; taking it back makes it deleted.
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), creator_id INTEGER NOT NULL,
    status TEXT NOT NULL, add_cutoff INTEGER NOT NULL, close_at INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL DEFAULT 0, service_fee INTEGER NOT NULL DEFAULT 0,
    message_id INTEGER, reminded INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER, finalized_at INTEGER, bill_total INTEGER);
-- item and price are copied so later menu edits don't change past orders
CREATE TABLE IF NOT EXISTS lines(
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id),
    user_id INTEGER NOT NULL, item_name TEXT NOT NULL, variant_name TEXT NOT NULL DEFAULT '',
    unit_price INTEGER NOT NULL, qty INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
    available INTEGER NOT NULL DEFAULT 1, custom INTEGER NOT NULL DEFAULT 0, created_at INTEGER);
CREATE TABLE IF NOT EXISTS shares(
    order_id INTEGER NOT NULL REFERENCES orders(id), user_id INTEGER NOT NULL,
    items INTEGER NOT NULL, delivery INTEGER NOT NULL, service INTEGER NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY(order_id, user_id));
-- status: pending | confirmed | rejected | cancelled. Only confirmed payments affect balances.
CREATE TABLE IF NOT EXISTS payments(
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
    payer_id INTEGER NOT NULL, payee_id INTEGER NOT NULL, amount INTEGER NOT NULL,
    status TEXT NOT NULL, created_by INTEGER, created_at INTEGER, decided_at INTEGER, message_id INTEGER);
-- status: type (voting on food type) -> restaurant (voting on a restaurant) -> done | cancelled.
-- Every stage or runoff is a new round; options holds the current round's choices as JSON.
CREATE TABLE IF NOT EXISTS votes(
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, creator_id INTEGER NOT NULL,
    status TEXT NOT NULL, round INTEGER NOT NULL DEFAULT 0, options TEXT NOT NULL DEFAULT '[]',
    runoff INTEGER NOT NULL DEFAULT 0, category TEXT, ends_at INTEGER NOT NULL,
    type_minutes INTEGER NOT NULL, rest_minutes INTEGER NOT NULL,
    add_minutes INTEGER NOT NULL, close_minutes INTEGER NOT NULL,
    message_id INTEGER, order_id INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS ballots(
    vote_id INTEGER NOT NULL REFERENCES votes(id), round INTEGER NOT NULL, user_id INTEGER NOT NULL,
    choice TEXT NOT NULL, PRIMARY KEY(vote_id, round, user_id));
-- web app: sign-in through the bot, browser sessions, push subscriptions
CREATE TABLE IF NOT EXISTS login_codes(
    code TEXT PRIMARY KEY, user_id INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS push_subs(
    endpoint TEXT PRIMARY KEY, user_id INTEGER NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
    created_at INTEGER);
-- kind: 'r' = restaurant, 'i' = menu item
CREATE TABLE IF NOT EXISTS favorites(
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, created_at INTEGER,
    PRIMARY KEY(user_id, kind, ref_id));
-- where people can be paid: a bank or wallet with the account / phone number and IBAN
CREATE TABLE IF NOT EXISTS pay_methods(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
    holder TEXT NOT NULL DEFAULT '', account TEXT NOT NULL DEFAULT '', iban TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', created_at INTEGER);
-- who said "yes, that is my order"; any change to their lines clears it, and unconfirmed lines are
-- dropped when adding closes
CREATE TABLE IF NOT EXISTS order_confirms(
    order_id INTEGER NOT NULL, user_id INTEGER NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(order_id, user_id));
-- "remind them" nudges from someone who is owed money, so they are not sent too often
CREATE TABLE IF NOT EXISTS reminders(
    from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(from_id, to_id));
-- people sharing one dish with the person who added it; status: pending (asked) | accepted.
-- The price is split equally between the owner and everyone who accepted.
CREATE TABLE IF NOT EXISTS line_partners(
    line_id INTEGER NOT NULL, user_id INTEGER NOT NULL, status TEXT NOT NULL, at INTEGER,
    PRIMARY KEY(line_id, user_id));
-- restaurant offers: public Telegram channels the bot reads (last_post = newest post seen), the offers found in
-- their posts (one post can hold several: part), and teammates saying a code no longer works.
-- status: active | ended (expired, or the channel marked it انتهى) | dead (reported not working).
-- One offer posted in several channels is one row; sources lists every channel/post it came from.
CREATE TABLE IF NOT EXISTS offer_channels(
    name TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', last_post INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1, added_by INTEGER, created_at INTEGER, checked_at INTEGER);
CREATE TABLE IF NOT EXISTS offers(
    id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, channel TEXT, post INTEGER, part INTEGER,
    name TEXT NOT NULL, headline TEXT NOT NULL DEFAULT '', pct INTEGER, amount INTEGER,
    code TEXT NOT NULL DEFAULT '', min_order INTEGER, max_off INTEGER, apps TEXT NOT NULL DEFAULT '',
    restaurant_id INTEGER, text TEXT NOT NULL DEFAULT '', photo TEXT NOT NULL DEFAULT '',
    vague INTEGER NOT NULL DEFAULT 0, posted_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', sources TEXT NOT NULL DEFAULT '[]',
    notified INTEGER NOT NULL DEFAULT 0, notified_at INTEGER, manual_by INTEGER, created_at INTEGER,
    UNIQUE(channel, post, part));
CREATE TABLE IF NOT EXISTS offer_reports(
    offer_id INTEGER NOT NULL, user_id INTEGER NOT NULL, at INTEGER, PRIMARY KEY(offer_id, user_id));
"""

_conn = None


def _under_tests():
    main = getattr(sys.modules.get("__main__"), "__spec__", None)
    return bool(main and main.name.split(".")[0] in ("unittest", "pytest"))


def conn():
    global _conn
    if _conn is None:
        # tests run on a temporary database; never let them reach the real one
        if _under_tests() and not os.path.realpath(config.DB_PATH).startswith(os.path.realpath(tempfile.gettempdir())):
            raise RuntimeError(f"tests must use a temporary database, not {config.DB_PATH}: set DB_PATH before "
                               "importing foodbot (see tests/test_web.py)")
        _conn = sqlite3.connect(config.DB_PATH)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        _migrate(_conn)
    return _conn


# columns added after the first release: (table, column, definition)
MIGRATIONS = [
    ("pay_methods", "label", "TEXT NOT NULL DEFAULT ''"),
    ("restaurants", "platform_label", "TEXT NOT NULL DEFAULT ''"),
    ("payments", "method", "TEXT NOT NULL DEFAULT ''"),
    ("restaurants", "shared", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "bill_total", "INTEGER"),
    ("restaurants", "category", "TEXT NOT NULL DEFAULT ''"),
    ("items", "section", "TEXT NOT NULL DEFAULT ''"),          # menu heading, e.g. مشروبات
    ("restaurants", "platform", "TEXT NOT NULL DEFAULT ''"),   # where we order from: hungerstation, jahez, ...
    ("restaurants", "link", "TEXT NOT NULL DEFAULT ''"),       # the restaurant's page in that app
    ("restaurants", "also", "TEXT NOT NULL DEFAULT ''"),       # other apps we can order it from: keeta,locate
    ("users", "title", "TEXT NOT NULL DEFAULT ''"),
    ("users", "bio", "TEXT NOT NULL DEFAULT ''"),
    ("users", "last_seen", "INTEGER"),
    ("orders", "ordered_at", "INTEGER"),   # organizer placed the order with the restaurant
    ("orders", "eta_at", "INTEGER"),       # when the food should arrive
    ("orders", "arrived_at", "INTEGER"),
    ("orders", "last_call", "INTEGER NOT NULL DEFAULT 0"),  # "2 minutes left" was sent
    ("orders", "near_sent", "INTEGER NOT NULL DEFAULT 0"),  # "the food is almost here" was sent
    ("items", "description", "TEXT NOT NULL DEFAULT ''"),     # from the restaurant's delivery app page
    ("items", "calories", "INTEGER"),
    ("users", "lang", "TEXT NOT NULL DEFAULT 'ar'"),  # the app's language: ar | en (pushes are sent in it)
    # English names for the app; empty = show the Arabic. category_en lists the types in the same order
    ("restaurants", "name_en", "TEXT NOT NULL DEFAULT ''"),
    ("restaurants", "category_en", "TEXT NOT NULL DEFAULT ''"),
    ("restaurants", "platform_label_en", "TEXT NOT NULL DEFAULT ''"),
    ("items", "name_en", "TEXT NOT NULL DEFAULT ''"),
    ("items", "section_en", "TEXT NOT NULL DEFAULT ''"),
    ("items", "description_en", "TEXT NOT NULL DEFAULT ''"),
    ("variants", "name_en", "TEXT NOT NULL DEFAULT ''"),
    # build-your-own restaurants (see builder.py): the restaurant's config, and a built dish's picks on its line
    ("restaurants", "builder", "TEXT NOT NULL DEFAULT ''"),
    ("lines", "options", "TEXT NOT NULL DEFAULT ''"),
    # splits: a bill paid outside the app. The creator is whoever paid; recorded_by typed it in; meal_on is
    # the day they ate (YYYY-MM-DD)
    ("orders", "kind", "TEXT NOT NULL DEFAULT ''"),
    ("orders", "recorded_by", "INTEGER"),
    ("orders", "meal_on", "TEXT NOT NULL DEFAULT ''"),
]
# the English columns, which the app (in English) and scripts/import_english.py write
EN_COLUMNS = {"restaurants": ("name_en", "category_en", "platform_label_en"),
              "items": ("name_en", "section_en", "description_en"), "variants": ("name_en",)}


def _migrate(c):
    for table, column, definition in MIGRATIONS:
        if column not in [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    c.commit()


def now():
    return int(time.time())


def _q(sql, args=()):
    return conn().execute(sql, args).fetchall()


def _one(sql, args=()):
    return conn().execute(sql, args).fetchone()


def _w(sql, args=()):
    c = conn()
    cur = c.execute(sql, args)
    c.commit()
    return cur.lastrowid


# ---------- users ----------

def upsert_user(uid, name, username):
    _w("INSERT INTO users(id, name, username) VALUES(?,?,?) "
       "ON CONFLICT(id) DO UPDATE SET name=excluded.name, username=excluded.username",
       (uid, name, username))


def get_user(uid):
    return _one("SELECT * FROM users WHERE id=?", (uid,))


def set_lang(uid, lang):
    _w("UPDATE users SET lang=? WHERE id=?", (lang, uid))


def user_langs(uids):
    """{uid: 'ar' | 'en'}"""
    if not uids:
        return {}
    return {r["id"]: r["lang"] for r in _q(f"SELECT id, lang FROM users WHERE id IN ({','.join('?' * len(uids))})",
                                           tuple(uids))}


# ---------- restaurants & menu ----------

def list_restaurants():
    return _q("SELECT * FROM restaurants WHERE active=1 ORDER BY name")


def get_restaurant(rid):
    return _one("SELECT * FROM restaurants WHERE id=?", (rid,))


def find_restaurant(name):
    return _one("SELECT * FROM restaurants WHERE active=1 AND lower(name)=lower(?)", (name,))


def add_restaurant(name, uid):
    return _w("INSERT INTO restaurants(name, created_by, created_at) VALUES(?,?,?)", (name, uid, now()))


def find_restaurant_any(name):
    """By name, hidden ones too (a listed one first)."""
    return _one("SELECT * FROM restaurants WHERE lower(name)=lower(?) ORDER BY active DESC, id LIMIT 1", (name,))


def add_hidden_restaurant(name, uid):
    """A restaurant only a split names: kept off the app's lists."""
    return _w("INSERT INTO restaurants(name, created_by, created_at, active) VALUES(?,?,?,0)", (name, uid, now()))


def set_shared(rid, shared):
    _w("UPDATE restaurants SET shared=? WHERE id=?", (int(shared), rid))


def set_builder(rid, config_text):
    """A restaurant's build-your-own config (JSON text, see builder.py), or '' to make it a normal restaurant."""
    _w("UPDATE restaurants SET builder=? WHERE id=?", (config_text, rid))


def set_category(rid, category):
    _w("UPDATE restaurants SET category=? WHERE id=?", (category, rid))


def set_platform(rid, platform, link, label="", also=""):
    _w("UPDATE restaurants SET platform=?, link=?, platform_label=?, also=? WHERE id=?", (platform, link, label, also, rid))


def set_restaurant_name(rid, name):
    _w("UPDATE restaurants SET name=? WHERE id=?", (name, rid))


def set_english(table, row_id, column, value):
    if column not in EN_COLUMNS.get(table, ()):
        raise ValueError(f"{table}.{column}")
    _w(f"UPDATE {table} SET {column}=? WHERE id=?", (value, row_id))


def english_names():
    """English names of every dish and size ever on a menu (orders copy the Arabic names):
    -> ([(item, name_en)], [(item, variant, name_en)]), current menus last so they win."""
    return (_q("SELECT name, name_en FROM items WHERE name_en!='' ORDER BY active, id"),
            _q("SELECT i.name AS item, v.name, v.name_en FROM variants v JOIN items i ON i.id=v.item_id "
               "WHERE v.name_en!='' ORDER BY v.active, v.id"))


def delete_restaurant(rid):
    _w("UPDATE restaurants SET active=0 WHERE id=?", (rid,))


def list_variants(item_id):
    return _q("SELECT * FROM variants WHERE item_id=? AND active=1 ORDER BY price, id", (item_id,))


def list_items(rid):
    """[(item, [variants])] for a restaurant."""
    items = _q("SELECT * FROM items WHERE restaurant_id=? AND active=1 ORDER BY name", (rid,))
    return [(it, list_variants(it["id"])) for it in items]


def get_item(iid):
    return _one("SELECT * FROM items WHERE id=? AND active=1", (iid,))


def get_variant(vid):
    return _one("SELECT * FROM variants WHERE id=? AND active=1", (vid,))


def find_item(rid, name):
    return _one("SELECT * FROM items WHERE restaurant_id=? AND active=1 AND lower(name)=lower(?)", (rid, name))


def upsert_item(rid, name, variants, section=None):
    """Add an item, or replace the prices of an existing one with the same name. Returns True if updated.
    `section` None keeps an existing item's section."""
    c = conn()
    row = find_item(rid, name)
    english = {}  # the new prices keep the English size names
    if row:
        iid = row["id"]
        english = {v["name"]: v["name_en"] for v in list_variants(iid)}
        c.execute("UPDATE variants SET active=0 WHERE item_id=?", (iid,))
        if section is not None:
            # a different section drops the old section's English name
            c.execute("UPDATE items SET section=?, section_en=CASE WHEN section=? THEN section_en ELSE '' END "
                      "WHERE id=?", (section, section, iid))
    else:
        iid = c.execute("INSERT INTO items(restaurant_id, name, section) VALUES(?,?,?)",
                        (rid, name, section or "")).lastrowid
    c.executemany("INSERT INTO variants(item_id, name, price, name_en) VALUES(?,?,?,?)",
                  [(iid, vname, price, english.get(vname, "")) for vname, price in variants])
    c.commit()
    return row is not None


def add_restaurant_menu(rid, items):
    """A whole imported menu in one go: items are dicts with name, section, description, calories, price and
    their English names. -> the new item ids, in order."""
    c = conn()
    ids = []
    for it in items:
        iid = c.execute("INSERT INTO items(restaurant_id, name, section, description, calories, name_en, section_en, "
                        "description_en) VALUES(?,?,?,?,?,?,?,?)",
                        (rid, it["name"], it["section"], it["description"], it["calories"], it["name_en"],
                         it["section_en"], it["description_en"])).lastrowid
        c.execute("INSERT INTO variants(item_id, name, price) VALUES(?,?,?)", (iid, "", it["price"]))
        ids.append(iid)
    c.commit()
    return ids


def delete_item(iid):
    _w("UPDATE items SET active=0 WHERE id=?", (iid,))


def set_item_section(iid, section, section_en=""):
    _w("UPDATE items SET section=?, section_en=? WHERE id=?", (section, section_en, iid))


def set_item_name(iid, name):
    _w("UPDATE items SET name=? WHERE id=?", (name, iid))


# ---------- orders ----------

def create_order(chat_id, rid, creator, add_cutoff, close_at, delivery, service, reminded):
    return _w("INSERT INTO orders(chat_id, restaurant_id, creator_id, status, add_cutoff, close_at, "
              "delivery_fee, service_fee, reminded, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (chat_id, rid, creator, "open", add_cutoff, close_at, delivery, service, int(reminded), now()))


def get_order(oid):
    return _one("SELECT * FROM orders WHERE id=?", (oid,))


def active_orders(chat_id):
    return _q("SELECT * FROM orders WHERE chat_id=? AND status IN ('open','locked','closed') ORDER BY id",
              (chat_id,))


def en_route_orders(chat_id, since):
    """Finalized orders whose food is still on the way (the bill can be approved before it arrives)."""
    return _q("SELECT * FROM orders WHERE chat_id=? AND status='finalized' AND ordered_at>=? AND arrived_at IS NULL "
              "ORDER BY id", (chat_id, since))


def latest_order(chat_id, since):
    """The newest order started since `since` that wasn't cancelled."""
    return _one("SELECT * FROM orders WHERE chat_id=? AND status!='cancelled' AND kind='' AND created_at>=? "
                "ORDER BY id DESC LIMIT 1",
                (chat_id, since))


def set_delivery(oid, ordered_at, eta_at):
    _w("UPDATE orders SET ordered_at=?, eta_at=?, arrived_at=NULL, near_sent=0 WHERE id=?", (ordered_at, eta_at, oid))


def food_on_the_way():
    return _q("SELECT * FROM orders WHERE ordered_at IS NOT NULL AND arrived_at IS NULL AND near_sent=0 "
              "AND status != 'cancelled' ORDER BY id")


def set_flag(oid, flag):
    assert flag in ("last_call", "near_sent")
    _w(f"UPDATE orders SET {flag}=1 WHERE id=?", (oid,))


def set_arrived(oid):
    _w("UPDATE orders SET arrived_at=? WHERE id=?", (now(), oid))


def running_orders():
    """Orders whose timers still matter, across all chats."""
    return _q("SELECT * FROM orders WHERE status IN ('open','locked') ORDER BY id")


def set_status(oid, status):
    _w("UPDATE orders SET status=? WHERE id=?", (status, oid))


def set_card(oid, message_id):
    _w("UPDATE orders SET message_id=? WHERE id=?", (message_id, oid))


def extend_order(oid, add_cutoff, close_at, reminded):
    """Adding reopens (or stays open) until the new cutoff."""
    _w("UPDATE orders SET status='open', add_cutoff=?, close_at=?, reminded=?, last_call=? WHERE id=?",
       (add_cutoff, close_at, int(reminded), int(add_cutoff - now() <= 120), oid))


def set_reminded(oid):
    _w("UPDATE orders SET reminded=1 WHERE id=?", (oid,))


def set_fee(oid, field, amount):
    assert field in ("delivery_fee", "service_fee")
    _w(f"UPDATE orders SET {field}=? WHERE id=?", (amount, oid))


def set_bill_total(oid, amount):
    _w("UPDATE orders SET bill_total=? WHERE id=?", (amount, oid))


def last_chat_id():
    row = _one("SELECT chat_id FROM orders ORDER BY id DESC LIMIT 1")
    return row["chat_id"] if row else None


# ---------- order lines ----------

def add_line(oid, uid, item_name, variant_name, price, qty, note, custom, options=""):
    return _w("INSERT INTO lines(order_id, user_id, item_name, variant_name, unit_price, qty, note, custom, "
              "options, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (oid, uid, item_name, variant_name, price, qty, note, int(custom), options, now()))


def set_line_bowl(lid, price, options):
    _w("UPDATE lines SET unit_price=?, options=? WHERE id=?", (price, options, lid))


def user_bowls(uid, rid, limit=200):
    """uid's built dishes at a restaurant, newest first, from orders that weren't cancelled."""
    return _q("SELECT l.options, l.created_at FROM lines l JOIN orders o ON o.id=l.order_id "
              "WHERE l.user_id=? AND o.restaurant_id=? AND l.options!='' AND o.status!='cancelled' "
              "ORDER BY l.id DESC LIMIT ?", (uid, rid, limit))


def get_lines(oid):
    return _q("SELECT * FROM lines WHERE order_id=? ORDER BY id", (oid,))


def user_lines(oid, uid):
    return _q("SELECT * FROM lines WHERE order_id=? AND user_id=? ORDER BY id", (oid, uid))


def get_line(lid):
    return _one("SELECT * FROM lines WHERE id=?", (lid,))


def set_line_qty(lid, qty):
    _w("UPDATE lines SET qty=? WHERE id=?", (qty, lid))


def set_line_price(lid, price):
    _w("UPDATE lines SET unit_price=? WHERE id=?", (price, lid))


def set_line_note(lid, note):
    _w("UPDATE lines SET note=? WHERE id=?", (note, lid))


def toggle_line(lid):
    _w("UPDATE lines SET available=1-available WHERE id=?", (lid,))


def delete_line(lid):
    _w("DELETE FROM line_partners WHERE line_id=?", (lid,))
    _w("DELETE FROM lines WHERE id=?", (lid,))


def confirm_user(oid, uid):
    _w("INSERT OR REPLACE INTO order_confirms(order_id, user_id, at) VALUES(?,?,?)", (oid, uid, now()))


def unconfirm_user(oid, uid):
    _w("DELETE FROM order_confirms WHERE order_id=? AND user_id=?", (oid, uid))


def confirmed_users(oid):
    return {r["user_id"] for r in _q("SELECT user_id FROM order_confirms WHERE order_id=?", (oid,))}


def delete_user_lines(oid, uid):
    _w("DELETE FROM line_partners WHERE line_id IN (SELECT id FROM lines WHERE order_id=? AND user_id=?)", (oid, uid))
    _w("DELETE FROM lines WHERE order_id=? AND user_id=?", (oid, uid))


# ---------- sharing a dish ----------

def order_partners(oid):
    """Everyone asked to share a line of this order: line_id, user_id, status, owner."""
    return _q("SELECT p.line_id, p.user_id, p.status, l.user_id AS owner FROM line_partners p "
              "JOIN lines l ON l.id=p.line_id WHERE l.order_id=? ORDER BY p.at", (oid,))


def line_partners(lid):
    return _q("SELECT * FROM line_partners WHERE line_id=? ORDER BY at", (lid,))


def add_partner(lid, uid):
    _w("INSERT OR IGNORE INTO line_partners(line_id, user_id, status, at) VALUES(?,?,'pending',?)", (lid, uid, now()))


def accept_partner(lid, uid):
    _w("UPDATE line_partners SET status='accepted', at=? WHERE line_id=? AND user_id=?", (now(), lid, uid))


def remove_partner(lid, uid):
    _w("DELETE FROM line_partners WHERE line_id=? AND user_id=?", (lid, uid))


def leave_shared_lines(oid, uid):
    _w("DELETE FROM line_partners WHERE user_id=? AND line_id IN (SELECT id FROM lines WHERE order_id=?)", (uid, oid))


def drop_pending_partners(oid):
    """Adding closed: invitations nobody answered are dropped (the owner keeps the whole dish)."""
    rows = _q("SELECT p.line_id, p.user_id, l.user_id AS owner FROM line_partners p JOIN lines l ON l.id=p.line_id "
              "WHERE l.order_id=? AND p.status='pending'", (oid,))
    _w("DELETE FROM line_partners WHERE status='pending' AND line_id IN (SELECT id FROM lines WHERE order_id=?)", (oid,))
    return rows


def partners_of(oids):
    """Accepted partners of these orders' lines: [(line_id, user_id)]."""
    if not oids:
        return []
    return _q(f"SELECT p.line_id, p.user_id FROM line_partners p JOIN lines l ON l.id=p.line_id "
              f"WHERE p.status='accepted' AND l.order_id IN ({','.join('?' * len(oids))})", tuple(oids))


def shared_lines_of(oids, uid):
    """Lines of these orders that this person shares (accepted) with whoever added them."""
    if not oids:
        return []
    return _q(f"SELECT l.* FROM lines l JOIN line_partners p ON p.line_id=l.id WHERE p.user_id=? AND p.status='accepted' "
              f"AND l.available=1 AND l.order_id IN ({','.join('?' * len(oids))}) ORDER BY l.id", (uid, *oids))


# ---------- finalize & shares ----------

def finalize_order(oid, shares):
    c = conn()
    c.executemany("INSERT OR REPLACE INTO shares(order_id, user_id, items, delivery, service, total) "
                  "VALUES(?,?,?,?,?,?)",
                  [(oid, u, s["items"], s["delivery"], s["service"], s["total"]) for u, s in shares.items()])
    c.execute("UPDATE orders SET status='finalized', finalized_at=? WHERE id=?", (now(), oid))
    c.commit()


def save_split(oid, chat_id, rid, payer, recorder, meal_on, delivery, service, bill_total, shares):
    """A new split (oid None) or a changed one, born finalized, with its shares replaced. -> order id.
    An edit keeps when it was first recorded, so payments made after that still count against it."""
    c, t = conn(), now()
    if oid is None:
        oid = c.execute("INSERT INTO orders(chat_id, restaurant_id, creator_id, status, add_cutoff, close_at, delivery_fee, "
                        "service_fee, bill_total, created_at, finalized_at, kind, recorded_by, meal_on) "
                        "VALUES(?,?,?,'finalized',?,?,?,?,?,?,?,'split',?,?)",
                        (chat_id, rid, payer, t, t, delivery, service, bill_total, t, t, recorder, meal_on)).lastrowid
    else:
        c.execute("UPDATE orders SET restaurant_id=?, creator_id=?, delivery_fee=?, service_fee=?, bill_total=?, meal_on=? "
                  "WHERE id=? AND kind='split'", (rid, payer, delivery, service, bill_total, meal_on, oid))
    c.execute("DELETE FROM shares WHERE order_id=?", (oid,))
    c.executemany("INSERT INTO shares(order_id, user_id, items, delivery, service, total) VALUES(?,?,?,?,?,?)",
                  [(oid, u, s["items"], s["delivery"], s["service"], s["total"]) for u, s in shares.items()])
    c.commit()
    return oid


def get_shares(oid):
    return _q("SELECT * FROM shares WHERE order_id=? ORDER BY total DESC", (oid,))


def get_share(oid, uid):
    return _one("SELECT * FROM shares WHERE order_id=? AND user_id=?", (oid, uid))


# ---------- ledger ----------

def obligations(chat_id):
    """(debtor, creditor, amount) for every finalized share; the order creator is the creditor."""
    return [tuple(r) for r in _q(
        "SELECT s.user_id, o.creator_id, s.total FROM shares s JOIN orders o ON o.id=s.order_id "
        "WHERE o.chat_id=? AND o.status='finalized'", (chat_id,))]


def confirmed_payments(chat_id):
    return [tuple(r) for r in _q(
        "SELECT payer_id, payee_id, amount FROM payments WHERE chat_id=? AND status='confirmed'", (chat_id,))]


def payments_since(chat_id, payee, payers, since):
    """How many transfers these people sent payee since then, waiting or confirmed."""
    if not payers:
        return 0
    return _one("SELECT COUNT(*) FROM payments WHERE chat_id=? AND payee_id=? AND status IN ('pending','confirmed') "
                f"AND created_at>=? AND payer_id IN ({','.join('?' * len(payers))})",
                (chat_id, payee, since, *payers))[0]


def pending_total(chat_id, payer, payee):
    row = _one("SELECT COALESCE(SUM(amount), 0) AS s FROM payments "
               "WHERE chat_id=? AND payer_id=? AND payee_id=? AND status='pending'", (chat_id, payer, payee))
    return row["s"]


def recent_payments(chat_id, uid, limit=15):
    """Confirmed transfers to or from this person, newest first."""
    return _q("SELECT * FROM payments WHERE chat_id=? AND status='confirmed' AND (payer_id=? OR payee_id=?) "
              "ORDER BY COALESCE(decided_at, created_at) DESC, id DESC LIMIT ?", (chat_id, uid, uid, limit))


def pending_payments_for(chat_id, uid):
    return _q("SELECT * FROM payments WHERE chat_id=? AND status='pending' AND (payer_id=? OR payee_id=?) "
              "ORDER BY id", (chat_id, uid, uid))


def add_payment(chat_id, payer, payee, amount, status, created_by, method=""):
    decided = now() if status == "confirmed" else None
    return _w("INSERT INTO payments(chat_id, payer_id, payee_id, amount, status, created_by, created_at, "
              "decided_at, method) VALUES(?,?,?,?,?,?,?,?,?)",
              (chat_id, payer, payee, amount, status, created_by, now(), decided, method))


def last_reminder(from_id, to_id):
    row = _one("SELECT at FROM reminders WHERE from_id=? AND to_id=?", (from_id, to_id))
    return row["at"] if row else None


def set_reminder(from_id, to_id):
    _w("INSERT OR REPLACE INTO reminders(from_id, to_id, at) VALUES(?,?,?)", (from_id, to_id, now()))


def get_payment(pid):
    return _one("SELECT * FROM payments WHERE id=?", (pid,))


def set_payment_status(pid, status):
    _w("UPDATE payments SET status=?, decided_at=? WHERE id=?", (status, now(), pid))


def set_payment_msg(pid, message_id):
    _w("UPDATE payments SET message_id=? WHERE id=?", (message_id, pid))


# ---------- votes ----------

def create_vote(chat_id, uid, type_minutes, rest_minutes, add_minutes, close_minutes):
    return _w("INSERT INTO votes(chat_id, creator_id, status, ends_at, type_minutes, rest_minutes, "
              "add_minutes, close_minutes, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (chat_id, uid, "type", now() + type_minutes * 60, type_minutes, rest_minutes,
               add_minutes, close_minutes, now()))


def get_vote(vid):
    return _one("SELECT * FROM votes WHERE id=?", (vid,))


def active_vote(chat_id):
    return _one("SELECT * FROM votes WHERE chat_id=? AND status IN ('type','restaurant') "
                "ORDER BY id DESC LIMIT 1", (chat_id,))


def running_votes():
    return _q("SELECT * FROM votes WHERE status IN ('type','restaurant') ORDER BY id")


def next_vote_round(vid, status, options, category, runoff, ends_at):
    _w("UPDATE votes SET status=?, options=?, category=COALESCE(?, category), runoff=?, ends_at=?, "
       "round=round+1 WHERE id=?", (status, options, category, int(runoff), ends_at, vid))


def set_vote_msg(vid, message_id):
    _w("UPDATE votes SET message_id=? WHERE id=?", (message_id, vid))


def set_vote_status(vid, status):
    _w("UPDATE votes SET status=? WHERE id=?", (status, vid))


def finish_vote(vid, oid):
    _w("UPDATE votes SET status='done', order_id=? WHERE id=?", (oid, vid))


def cast_ballot(vid, rnd, uid, choice):
    _w("INSERT OR REPLACE INTO ballots(vote_id, round, user_id, choice) VALUES(?,?,?,?)",
       (vid, rnd, uid, choice))


def ballots(vid, rnd):
    return _q("SELECT * FROM ballots WHERE vote_id=? AND round=? ORDER BY rowid", (vid, rnd))


def vote_voters(vid):
    """Everyone who voted in any round, in the order they first voted."""
    return [r["user_id"] for r in _q(
        "SELECT user_id FROM ballots WHERE vote_id=? GROUP BY user_id ORDER BY MIN(rowid)", (vid,))]


# ---------- reports ----------

def finalized_orders(chat_id, limit):
    return _q("SELECT o.*, r.name AS restaurant, r.name_en AS restaurant_en, (SELECT SUM(total) FROM shares WHERE order_id=o.id) AS total "
              "FROM orders o JOIN restaurants r ON r.id=o.restaurant_id "
              "WHERE o.chat_id=? AND o.status='finalized' ORDER BY o.finalized_at DESC LIMIT ?",
              (chat_id, limit))


def past_orders(chat_id, limit):
    """Finished orders (approved or cancelled), newest first, with the restaurant's details."""
    return _q("SELECT o.*, r.name AS restaurant, r.name_en AS restaurant_en, r.category, r.category_en, r.platform, "
              "r.platform_label, r.platform_label_en, r.also, r.shared, "
              "COALESCE(o.finalized_at, o.created_at) AS at FROM orders o JOIN restaurants r ON r.id=o.restaurant_id "
              "WHERE o.chat_id=? AND o.status IN ('finalized','cancelled') ORDER BY at DESC, o.id DESC LIMIT ?", (chat_id, limit))


def shares_of(oids):
    if not oids:
        return []
    return _q(f"SELECT * FROM shares WHERE order_id IN ({','.join('?' * len(oids))})", tuple(oids))


def lines_of(oids, uid):
    if not oids:
        return []
    return _q(f"SELECT * FROM lines WHERE user_id=? AND available=1 AND order_id IN ({','.join('?' * len(oids))}) "
              "ORDER BY id", (uid, *oids))


def shares_between(chat_id, start, end):
    return _q("SELECT s.user_id, s.total, o.id AS order_id, r.name AS restaurant, r.name_en AS restaurant_en "
              "FROM shares s JOIN orders o ON o.id=s.order_id JOIN restaurants r ON r.id=o.restaurant_id "
              "WHERE o.chat_id=? AND o.status='finalized' AND o.finalized_at>=? AND o.finalized_at<?",
              (chat_id, start, end))


def lines_between(chat_id, start, end):
    """Every line of the orders finalized in [start, end), with the order's organizer and food type."""
    return _q("SELECT l.user_id, l.item_name, l.qty, o.id AS order_id, o.creator_id, r.category "
              "FROM lines l JOIN orders o ON o.id=l.order_id JOIN restaurants r ON r.id=o.restaurant_id "
              "WHERE o.chat_id=? AND o.status='finalized' AND o.finalized_at>=? AND o.finalized_at<? "
              "AND l.available=1", (chat_id, start, end))


def payments_between(chat_id, start, end):
    return _q("SELECT * FROM payments WHERE chat_id=? AND status='confirmed' AND created_at>=? AND created_at<?",
              (chat_id, start, end))


def last_owed_order(chat_id, payer, payee, before):
    """When the latest order organized by payee that payer had a share in was finalized."""
    row = _one("SELECT MAX(o.finalized_at) AS t FROM orders o JOIN shares s ON s.order_id=o.id "
               "WHERE o.chat_id=? AND o.status='finalized' AND o.creator_id=? AND s.user_id=? AND o.finalized_at<=?",
               (chat_id, payee, payer, before))
    return row["t"] if row else None


def ballots_between(chat_id, start, end):
    return _q("SELECT b.user_id, COUNT(*) AS n FROM ballots b JOIN votes v ON v.id=b.vote_id "
              "WHERE v.chat_id=? AND v.created_at>=? AND v.created_at<? GROUP BY b.user_id", (chat_id, start, end))


# ---------- web app ----------

def list_users():
    return _q("SELECT * FROM users ORDER BY name")


def add_login_code(code):
    _w("DELETE FROM login_codes WHERE created_at<?", (now() - 3600,))
    _w("INSERT INTO login_codes(code, created_at) VALUES(?,?)", (code, now()))


def get_login_code(code):
    return _one("SELECT * FROM login_codes WHERE code=?", (code,))


def confirm_login_code(code, uid):
    _w("UPDATE login_codes SET user_id=? WHERE code=?", (uid, code))


def delete_login_code(code):
    _w("DELETE FROM login_codes WHERE code=?", (code,))


def add_session(token, uid):
    _w("INSERT INTO sessions(token, user_id, created_at) VALUES(?,?,?)", (token, uid, now()))


def session_user(token):
    row = _one("SELECT user_id FROM sessions WHERE token=?", (token,))
    return row["user_id"] if row else None


def delete_session(token):
    _w("DELETE FROM sessions WHERE token=?", (token,))


def add_push_sub(uid, endpoint, p256dh, auth):
    _w("INSERT OR REPLACE INTO push_subs(endpoint, user_id, p256dh, auth, created_at) VALUES(?,?,?,?,?)",
       (endpoint, uid, p256dh, auth, now()))


def push_subs(uids=None):
    rows = _q("SELECT * FROM push_subs")
    return [r for r in rows if uids is None or r["user_id"] in uids]


def delete_push_sub(endpoint):
    _w("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))


def user_vote_choice(vid, rnd, uid):
    row = _one("SELECT choice FROM ballots WHERE vote_id=? AND round=? AND user_id=?", (vid, rnd, uid))
    return row["choice"] if row else None


def payments_list(chat_id, limit):
    return _q("SELECT * FROM payments WHERE chat_id=? ORDER BY id DESC LIMIT ?", (chat_id, limit))


def touch_user(uid):
    _w("UPDATE users SET last_seen=? WHERE id=?", (now(), uid))


def set_profile(uid, title, bio):
    _w("UPDATE users SET title=?, bio=? WHERE id=?", (title, bio, uid))


# ---------- favorites ----------

def favorites(uid):
    return _q("SELECT kind, ref_id FROM favorites WHERE user_id=? ORDER BY created_at DESC", (uid,))


def toggle_favorite(uid, kind, ref_id):
    """Returns True if it is now a favorite."""
    if _one("SELECT 1 FROM favorites WHERE user_id=? AND kind=? AND ref_id=?", (uid, kind, ref_id)):
        _w("DELETE FROM favorites WHERE user_id=? AND kind=? AND ref_id=?", (uid, kind, ref_id))
        return False
    _w("INSERT INTO favorites(user_id, kind, ref_id, created_at) VALUES(?,?,?,?)", (uid, kind, ref_id, now()))
    return True


# ---------- payment methods ----------

def pay_methods(uid):
    return _q("SELECT * FROM pay_methods WHERE user_id=? ORDER BY id", (uid,))


def get_pay_method(mid):
    return _one("SELECT * FROM pay_methods WHERE id=?", (mid,))


def save_pay_method(uid, mid, kind, holder, account, iban, note, label=""):
    if mid:
        _w("UPDATE pay_methods SET kind=?, holder=?, account=?, iban=?, note=?, label=? WHERE id=? AND user_id=?",
           (kind, holder, account, iban, note, label, mid, uid))
        return mid
    return _w("INSERT INTO pay_methods(user_id, kind, holder, account, iban, note, label, created_at) "
              "VALUES(?,?,?,?,?,?,?,?)", (uid, kind, holder, account, iban, note, label, now()))


def delete_pay_method(uid, mid):
    _w("DELETE FROM pay_methods WHERE id=? AND user_id=?", (mid, uid))


# ---------- people ----------

def user_shares(chat_id, uid):
    """Finalized orders this person paid a share of, newest first."""
    return _q("SELECT s.total, o.id AS order_id, o.finalized_at, o.creator_id, r.id AS restaurant_id, "
              "r.name AS restaurant, r.name_en AS restaurant_en, r.category FROM shares s JOIN orders o ON o.id=s.order_id "
              "JOIN restaurants r ON r.id=o.restaurant_id "
              "WHERE o.chat_id=? AND o.status='finalized' AND s.user_id=? ORDER BY o.finalized_at DESC",
              (chat_id, uid))


def user_top_items(chat_id, uid, limit):
    return _q("SELECT l.item_name AS name, SUM(l.qty) AS qty FROM lines l JOIN orders o ON o.id=l.order_id "
              "WHERE o.chat_id=? AND o.status='finalized' AND l.user_id=? AND l.available=1 "
              "GROUP BY l.item_name ORDER BY qty DESC LIMIT ?", (chat_id, uid, limit))


def organized_count(chat_id, uid):
    return _one("SELECT COUNT(*) AS n FROM orders WHERE chat_id=? AND status='finalized' AND creator_id=?",
                (chat_id, uid))["n"]


# ---------- offers ----------

def offer_channels(active_only=True):
    return _q("SELECT * FROM offer_channels" + (" WHERE active=1" if active_only else "") + " ORDER BY created_at")


def get_offer_channel(name):
    return _one("SELECT * FROM offer_channels WHERE name=? COLLATE NOCASE", (name,))


def add_offer_channel(name, title, uid):
    _w("INSERT INTO offer_channels(name, title, added_by, created_at) VALUES(?,?,?,?) "
       "ON CONFLICT(name) DO UPDATE SET active=1, title=excluded.title", (name, title, uid, now()))


def set_channel_seen(name, last_post, title=None):
    _w("UPDATE offer_channels SET last_post=MAX(last_post, ?), checked_at=?, title=COALESCE(?, title) WHERE name=?",
       (last_post, now(), title, name))


def add_offer(o):
    cols = list(o)
    return _w(f"INSERT OR IGNORE INTO offers({', '.join(cols)}, created_at) VALUES({', '.join('?' * len(cols))}, ?)",
              [o[c] for c in cols] + [now()])


def get_offer(oid):
    return _one("SELECT * FROM offers WHERE id=?", (oid,))


def offer_by_key(key, since):
    return _one("SELECT * FROM offers WHERE key=? AND posted_at>=? AND status!='dead' ORDER BY id DESC LIMIT 1",
                (key, since))


def offers_of_post(channel, post):
    return _q("SELECT * FROM offers WHERE channel=? AND post=?", (channel, post))


def set_offer_sources(oid, sources, expires_at):
    _w("UPDATE offers SET sources=?, expires_at=MAX(expires_at, ?) WHERE id=?", (sources, expires_at, oid))


def set_offer_status(oid, status):
    _w("UPDATE offers SET status=? WHERE id=?", (status, oid))


def expire_offers():
    _w("UPDATE offers SET status='ended' WHERE status='active' AND expires_at<=?", (now(),))


def active_offers():
    return _q("SELECT * FROM offers WHERE status='active' AND expires_at>? ORDER BY posted_at DESC", (now(),))


def report_offer(oid, uid):
    _w("INSERT OR IGNORE INTO offer_reports(offer_id, user_id, at) VALUES(?,?,?)", (oid, uid, now()))


def offer_reports(oids):
    if not oids:
        return []
    return _q(f"SELECT * FROM offer_reports WHERE offer_id IN ({','.join('?' * len(oids))})", list(oids))
