"""Web Push notifications for the PWA (VAPID). Sending runs in a thread so the bot loop never blocks."""
import asyncio
import base64
import json
import logging
import os
import re

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from . import config, db

log = logging.getLogger(__name__)

_vapid = None


def vapid():
    """Load the VAPID key, creating it on first run."""
    global _vapid
    if _vapid is None:
        if not os.path.exists(config.VAPID_FILE):
            v = Vapid()
            v.generate_keys()
            v.save_key(config.VAPID_FILE)
            os.chmod(config.VAPID_FILE, 0o600)
        _vapid = Vapid.from_file(config.VAPID_FILE)
    return _vapid


def public_key():
    raw = vapid().public_key.public_bytes(serialization.Encoding.X962,
                                          serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _claims():
    sub = config.APP_URL if config.APP_URL.startswith("https://") else "mailto:noreply@example.com"
    return {"sub": sub}


def _send_one(sub, payload, ttl=3600):
    """-> False if the subscription is gone and should be deleted.
    Urgency high: the phone delivers it right away instead of batching it to save battery."""
    try:
        webpush({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                payload, vapid_private_key=vapid(), vapid_claims=_claims(), ttl=ttl, headers={"Urgency": "high"})
        return True
    except WebPushException as e:
        code = e.response.status_code if e.response is not None else None
        if code in (404, 410):
            return False
        log.warning("push failed (%s): %s", code, e)
        return True
    except Exception as e:  # network errors etc.
        log.warning("push failed: %s", e)
        return True


def _test_redirect(uids, title, exclude):
    """Test mode: one notification to the tester, saying who it was meant for."""
    from .common import name
    if uids is None:
        who = ("الكل", "everyone")
    else:
        targets = [u for u in uids if u not in exclude]
        if not targets:
            return None, title
        who = ("، ".join(name(u) for u in targets[:4]) + ("…" if len(targets) > 4 else ""),) * 2
    return [config.TEST_USER], (f"🧪 [→ {who[0]}] {text_in(title, 'ar')}", f"🧪 [→ {who[1]}] {text_in(title, 'en')}")


def text_in(text, lang):
    """A title or body is one text, or (Arabic, English) so each person gets it in their app's language."""
    if isinstance(text, tuple):
        return text[1] if lang == "en" and text[1] else text[0]
    return text


def tag_of(url):
    """Notifications about the same order share a tag, so each new one replaces the last on the lock screen:
    one card per order that keeps updating, the closest a web app gets to a Live Activity."""
    m = re.search(r"#/(order)/(\d+)|#/(vote)\b", url or "")
    return None if not m else f"order-{m.group(2)}" if m.group(1) else "vote"


async def send(uids, title, body, url="/", exclude=(), ttl=3600, sound="chime"):
    """Notify these users (None = everyone subscribed), skipping `exclude`.
    `title` and `body`: a text, or (Arabic, English) — each person gets their app's language (users.lang).
    `sound`: what an open app plays — "alarm" (the loud siren, only when the food arrives) or "chime".
    `ttl`: drop it if the phone is offline longer than this (a countdown is useless once it's over)."""
    if config.TEST_MODE:
        uids, title = _test_redirect(list(uids) if uids is not None else None, title, exclude)
        if uids is None:
            return
        exclude = ()
    subs = [s for s in db.push_subs(set(uids) if uids is not None else None) if s["user_id"] not in exclude]
    if not subs:
        return
    langs = db.user_langs({s["user_id"] for s in subs})
    payloads = {lang: json.dumps({"title": text_in(title, lang), "body": text_in(body, lang), "url": url,
                                  "tag": tag_of(url), "sound": sound}, ensure_ascii=False) for lang in ("ar", "en")}
    loop = asyncio.get_running_loop()
    results = await asyncio.gather(*(loop.run_in_executor(None, _send_one, dict(s), payloads[langs.get(s["user_id"]) or "ar"], ttl)
                                     for s in subs))
    for s, ok in zip(subs, results):
        if not ok:
            db.delete_push_sub(s["endpoint"])
