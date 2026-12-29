import os
from datetime import time
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
# Lock the bot to one group. Leave empty while setting up, then use /chatid to find it.
GROUP_ID = int(os.environ["GROUP_ID"]) if os.environ.get("GROUP_ID") else None
TZ = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Riyadh"))
DB_PATH = os.environ.get("DB_PATH", "foodices.db")
CURRENCY = "ر.س"

CUTOFF_REMINDER_MINUTES = int(os.environ.get("CUTOFF_REMINDER_MINUTES", "10"))

_h, _m = os.environ.get("DEBT_REMINDER_TIME", "10:00").split(":")
DEBT_REMINDER_TIME = time(int(_h), int(_m), tzinfo=TZ)
# 0 = Sunday ... 6 = Saturday. Empty disables the reminder.
DEBT_REMINDER_DAYS = tuple(
    int(d) for d in os.environ.get("DEBT_REMINDER_DAYS", "0,1,2,3,4").split(",") if d.strip()
)

# ---------- web app (PWA) ----------
# Public address of the app, e.g. https://foodices.ngrok-free.app (used in links and push notifications)
APP_URL = os.environ.get("APP_URL", "http://localhost:28417").rstrip("/")
WEB_PORT = int(os.environ.get("WEB_PORT", "28417"))
# 1 = the bot still posts order/vote cards in the group (while testing the app). 0 = app only.
GROUP_FEATURES = os.environ.get("GROUP_FEATURES", "1") == "1"
# 1 = while GROUP_FEATURES is off, still tell the group (one message) when an order or a vote starts,
# with a button to the app, so people who have not joined the app yet know about it.
GROUP_ANNOUNCE = os.environ.get("GROUP_ANNOUNCE", "1") == "1"
VAPID_FILE = os.environ.get("VAPID_FILE", "vapid_private.pem")

# Admins can open the app as any teammate (read-only) to see exactly what they see.
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x}

# ---------- test mode ----------
# TEST_MODE=1 runs everything on a copy of the database (TEST_DB_PATH) and sends every phone
# notification and Telegram message to TEST_USER only, labelled with who it was meant for.
# Nobody else can use the app meanwhile. TEST_USER can act as any teammate to test both sides.
TEST_MODE = os.environ.get("TEST_MODE") == "1"
TEST_USER = int(os.environ["TEST_USER"]) if os.environ.get("TEST_USER") else None
if TEST_MODE:
    if not TEST_USER:
        raise SystemExit("TEST_MODE needs TEST_USER (the Telegram id that receives everything)")
    DB_PATH = os.environ.get("TEST_DB_PATH", "foodices-test.db")
    GROUP_FEATURES = False
