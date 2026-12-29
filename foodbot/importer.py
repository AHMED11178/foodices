"""Bring a restaurant in from a delivery app, with its menu and photos: an optional add-on.

The public code has no importer. A server that has one puts it in foodbot/importer_addon.py (ignored by git).
That module provides:

    NAME = ("<Arabic name>", "<English name>")      # the app shows "Search <name>", "From <name>"
    NOTE = ("<Arabic note>", "<English note>")      # shown above the menu preview (or "" for none)
    async def search(query) -> [{"id", "title", "kinds", "logo", "rating", "km", "open", "have"}, ...]
    async def menu(vid) -> {"id", "name", "logo", "cover", "rating", "kinds", "have", "photos", "sections"}
    async def add(uid, vid, skip) -> {"id": new restaurant id, "items": how many dishes were added}

Without it, the app only offers adding a restaurant by hand, and these calls answer "not available".
"""
from .common import tr

try:
    from . import importer_addon as addon
except ImportError:
    addon = None


def label():
    """{"name", "note"} in the request's language, or None when there is no importer."""
    if addon is None:
        return None
    note = getattr(addon, "NOTE", "")
    return {"name": tr(*addon.NAME), "note": tr(*note) if note else ""}


def _addon():
    if addon is None:
        from .service import Error
        raise Error(tr("❗ الاستيراد غير متاح هنا", "❗ Import isn't available here"))
    return addon


async def search(query):
    return await _addon().search(query)


async def menu(vid):
    return await _addon().menu(vid)


async def add(uid, vid, skip=()):
    return await _addon().add(uid, vid, skip)
