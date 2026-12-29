"""Make a fresh copy of the real database for test mode.

    python -m foodbot.testmode            # copy foodices.db -> foodices-test.db

Then start the bot with TEST_MODE=1 TEST_USER=<your Telegram id>. The real database is never touched;
when testing is done, start the bot normally again and the copy can be deleted.
"""
import os
import sqlite3
import sys

REAL = os.environ.get("DB_PATH", "foodices.db")
TEST = os.environ.get("TEST_DB_PATH", "foodices-test.db")


def main():
    tester = int(os.environ["TEST_USER"]) if os.environ.get("TEST_USER") else None
    src = sqlite3.connect(REAL)
    dst = sqlite3.connect(TEST + ".new")
    src.backup(dst)
    src.close()
    if tester:  # only the tester's phone is subscribed in the copy
        dst.execute("DELETE FROM push_subs WHERE user_id != ?", (tester,))
    dst.commit()
    dst.close()
    os.replace(TEST + ".new", TEST)
    print(f"fresh test copy: {TEST}")


if __name__ == "__main__":
    sys.exit(main())
