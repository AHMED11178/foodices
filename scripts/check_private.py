"""Fail if a private file or secret is about to go into the repo. CI runs it on every pull request.

Checks the files git tracks (including staged ones): their paths against the private ones listed in .gitignore,
and their contents for private keys and Telegram bot tokens.

    python3 scripts/check_private.py
"""
import fnmatch
import re
import subprocess
import sys

PRIVATE_PATHS = [
    ".env", "*.pem", "*.db", "*.db.*", "*.db-*", "*.sqlite*", "*.sql", "*.log",
    "avatars/*", "receipts/*", "webapp/dishes/*", "webapp/covers/*", "webapp/logos/*", "webapp/cuisines/*",
    "*hungerstation*", "foodbot/importer_addon.py", "scripts/fill_dish_photos.py",
    ".private/*", "CLAUDE.local.md", "bin/*",
]
ALLOWED = {"menus/example.txt", "menus/example-bowl.json", "menus/example-salad.json"}
SECRETS = [
    ("a private key", re.compile("-----BEGIN " + r"[A-Z ]*PRIVATE KEY-----")),
    ("a Telegram bot token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
]


def tracked():
    out = subprocess.run(["git", "ls-files", "-c", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def problems(paths):
    for path in paths:
        if path in ALLOWED:
            continue
        name = path.rsplit("/", 1)[-1]
        if any(fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(name, pat) for pat in PRIVATE_PATHS) \
                or (path.startswith("menus/") and path not in ALLOWED):
            yield f"{path}: private file (see .gitignore)"
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue  # pictures and other binary files
        for what, pattern in SECRETS:
            if pattern.search(text):
                yield f"{path}: looks like it contains {what}"


if __name__ == "__main__":
    found = list(problems(tracked()))
    for p in found:
        print("✗", p)
    if found:
        sys.exit("Private files or secrets found. Remove them from the commit (git rm --cached <file>).")
    print("✓ no private files or secrets")
