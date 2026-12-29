"""Import restaurant menus from menus/*.txt into the bot database.

File format:
    # Restaurant name
    // comment
    بيبسي 4.50
    شاورما: عادي 10، بجبن 11

A header can carry flags after "|":
    # كوخ البخاري | مشترك | نوع: رز ودجاج
"مشترك" makes a headcount restaurant: item lines are just names, people pick one,
and the final bill total is split equally. "نوع: ..." sets the food type used by /vote.

Items whose prices still contain ؟ are skipped. Existing items with the same
name get their prices replaced. Run with --dry-run to only check the files.

    .venv/bin/python scripts/import_menus.py [--dry-run] [menus/raiq.txt ...]
"""
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from foodbot import db  # noqa: E402
from foodbot.common import money, parse_item_line  # noqa: E402


def parse_file(path):
    """-> [(restaurant, [(item, variants)], [problem lines], shared, category)]"""
    out = []
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("#"):
            title, *flags = [p.strip() for p in line.lstrip("#").split("|")]
            category = next((f.split(":", 1)[1].strip() for f in flags if f.startswith("نوع:")), "")
            out.append((title, [], [], "مشترك" in flags, category))
            continue
        if not out:
            raise SystemExit(f"{path}: item before any '# restaurant' line: {line}")
        if out[-1][3]:
            out[-1][1].append((line, [("", 0)]))
            continue
        parsed = None if "؟" in line else parse_item_line(line)
        (out[-1][1] if parsed else out[-1][2]).append(parsed or line)
    return out


def main(args):
    dry = "--dry-run" in args
    paths = [a for a in args if a != "--dry-run"] or sorted(glob.glob("menus/*.txt"))
    for path in paths:
        for restaurant, items, problems, shared, category in parse_file(path):
            mode = (" [shared bill]" if shared else "") + (f" [type: {category}]" if category else "")
            print(f"\n== {restaurant}{mode} ({path}): {len(items)} items, {len(problems)} skipped")
            for name, variants in items:
                prices = "، ".join(f"{v} {money(p)}".strip() for v, p in variants)
                print(f"  ✓ {name}" if shared else f"  ✓ {name}: {prices}")
            for p in problems:
                print(f"  ✗ {p}")
            if dry or not items:
                continue
            r = db.find_restaurant(restaurant)
            rid = r["id"] if r else db.add_restaurant(restaurant, 0)
            db.set_shared(rid, shared)
            if category:
                db.set_category(rid, category)
            for name, variants in items:
                db.upsert_item(rid, name, variants)
    print("\n(dry run — nothing saved)" if dry else "\nSaved.")


if __name__ == "__main__":
    main(sys.argv[1:])
