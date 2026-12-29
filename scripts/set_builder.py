"""Make a restaurant build-your-own (see foodbot/builder.py), or a normal restaurant again.

    .venv/bin/python scripts/set_builder.py <restaurant id> <config.json> [--hide-dishes] [--dry-run]
    .venv/bin/python scripts/set_builder.py <restaurant id> --clear

The config is checked first (menus/example-bowl.json shows the format). --hide-dishes also hides the restaurant's
menu dishes (they stay in the database; nothing is deleted). Back up the database before running it for real.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from foodbot import builder, db  # noqa: E402


def main(args):
    if len(args) < 2 or not args[0].isdigit():
        sys.exit(__doc__)
    rid, dry = int(args[0]), "--dry-run" in args
    r = db.get_restaurant(rid)
    if not r:
        sys.exit(f"no restaurant {rid}")
    if args[1] == "--clear":
        print(f"{r['name']}: back to a normal restaurant" + (" (dry run)" if dry else ""))
        if not dry:
            db.set_builder(rid, "")
        return
    text = open(args[1], encoding="utf-8").read()
    try:
        cfg = builder.parse(text)
    except builder.Invalid as e:
        sys.exit(f"✗ {args[1]}: {e}")
    sections = ", ".join(f"{s['key']} {len(s['items'])}" for s in cfg["sections"])
    print(f"✓ {cfg['name'][1]}: {cfg['price'] / 100:g} SAR, {cfg['discount']}% off, {sections}")
    dishes = [it for it, _ in db.list_items(rid)]
    print(f"{r['name']}: {len(dishes)} menu dishes" + (", hiding them" if "--hide-dishes" in args else ""))
    if dry:
        print("(dry run: nothing saved)")
        return
    db.set_builder(rid, text)
    if "--hide-dishes" in args:
        for it in dishes:
            db.conn().execute("UPDATE items SET active=0 WHERE id=?", (it["id"],))
        db.conn().commit()
    print("saved")


if __name__ == "__main__":
    main(sys.argv[1:])
