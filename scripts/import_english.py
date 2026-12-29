"""Import English names for the app's English mode from a JSON file into the bot database.

File format (ids as in the database; leave a field out to keep what is there, "" clears it):
    {"restaurants": {"12": {"name_en": "Al Baik", "category_en": "Chicken, Fast food", "platform_label_en": ""}},
     "items": {"340": {"name_en": "Chicken Burger", "section_en": "Burgers", "description_en": "..."}},
     "variants": {"981": "Large"}}

category_en lists the restaurant's types in the same order as the Arabic ones (category), separated by ", ".
Unknown ids are reported and skipped. Run with --dry-run to only check the file.

    .venv/bin/python scripts/import_english.py [--dry-run] english.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from foodbot import db  # noqa: E402
from foodbot.common import split_categories  # noqa: E402

TABLES = {"restaurants": db.get_restaurant, "items": lambda i: db.conn().execute(
    "SELECT * FROM items WHERE id=?", (i,)).fetchone(), "variants": lambda i: db.conn().execute(
    "SELECT * FROM variants WHERE id=?", (i,)).fetchone()}


def changes(data):
    """-> [(table, id, column, old, new)], [problems]"""
    out, problems = [], []
    for table, get in TABLES.items():
        for key, fields in (data.get(table) or {}).items():
            if table == "variants":
                fields = {"name_en": fields}
            row = get(int(key)) if str(key).isdigit() else None
            if not row:
                problems.append(f"{table} {key}: not found")
                continue
            for column, value in fields.items():
                if column not in db.EN_COLUMNS[table] or not isinstance(value, str):
                    problems.append(f"{table} {key}: bad field {column}")
                    continue
                value = value.strip()
                if column == "category_en" and value and \
                        len(split_categories(value)) != len(split_categories(row["category"])):
                    problems.append(f"{table} {key}: {value!r} doesn't have as many types as {row['category']!r}")
                if row[column] != value:
                    out.append((table, row["id"], column, row[column], value))
    return out, problems


def main(args):
    dry = "--dry-run" in args
    paths = [a for a in args if a != "--dry-run"]
    if len(paths) != 1:
        raise SystemExit(__doc__)
    with open(paths[0], encoding="utf-8") as f:
        todo, problems = changes(json.load(f))
    for table, rid, column, old, new in todo:
        print(f"  ✓ {table} {rid} {column}: {old!r} -> {new!r}")
    for p in problems:
        print(f"  ✗ {p}")
    if not dry:
        for table, rid, column, _, new in todo:
            db.set_english(table, rid, column, new)
    print(f"\n{len(todo)} changes, {len(problems)} problems" + (" (dry run — nothing saved)" if dry else " — saved."))


if __name__ == "__main__":
    main(sys.argv[1:])
