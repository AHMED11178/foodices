# Foodices: notes for Claude

A Telegram bot plus an installable web app (PWA) for a team that orders food together: group orders with cutoff
times, order-by-vote, fair bill splitting, and balances that change only when the receiver confirms a payment.
Arabic first, with an English mode. Money is SAR. One Python process runs both the bot and the web server.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python -W ignore -m unittest discover -s tests             # all tests (temporary DB, no network)
.venv/bin/python -W ignore -m unittest discover -s tests -k offers   # tests whose name matches
.venv/bin/python -m foodbot                                          # run (needs a .env, see .env.example)
```

A "bad input" traceback in the test output is expected (a test sends a broken request on purpose).

## Map of the code

| File | What it does |
|---|---|
| `foodbot/service.py` | All business rules for the app and the timers: orders, bills, votes, money, menus. Raises `Error` with a message the app shows as is. |
| `foodbot/web.py` | aiohttp JSON API under `/api` and the static files. Routes stay thin: read the request, call `service`, return `ok(...)`. |
| `foodbot/hub.py` | Where events go: Web Push to phones, and the group chat while `GROUP_FEATURES=1`. |
| `foodbot/db.py` | SQLite. Schema at the top; new columns go in `MIGRATIONS`. |
| `foodbot/ledger.py` | Pure money logic (shares, netting debts). |
| `foodbot/main.py`, `orders.py`, `voting.py`, `menu.py`, `money.py`, `reports.py` | The Telegram bot: commands, cards and buttons in the group. |
| `foodbot/jobs.py` | Scheduled jobs: order/vote timers, offer channels, debt reminder, monthly summary. |
| `foodbot/offers.py` | Restaurant deals read from public Telegram channel pages. |
| `foodbot/receipt.py`, `ocr.py`, `ocr.swift` | Reading bill and menu photos (macOS text recognition). |
| `foodbot/push.py` | Web Push (VAPID). |
| `foodbot/importer.py` | Hook for an optional, private "import a restaurant from a delivery app" add-on. |
| `foodbot/common.py` | Formatting, parsing, `tr()`, `loc()`, Telegram helpers. |
| `foodbot/config.py` | Settings from `.env`. |
| `webapp/app.js` | The whole PWA: one vanilla JS file, no build step. Pages are functions named `page...`, routed by hash. |
| `webapp/app.css`, `index.html`, `sw.js` | Styles, shell, service worker (offline shell cache). |
| `tests/test_web.py` | End to end through the real HTTP API with a fake bot and fake push. `WebBase` has the helpers: `ok`, `fails`, `restaurant`, `order`. |
| `tests/test_flow.py`, `tests/test_logic.py` | Bot flows; pure logic. |

## Conventions

- **Money is integer halalas** everywhere (1 SAR = 100). Format with `common.money` / `app_money`, parse with
  `common.parse_amount`. Never use floats for money.
- **Every text a person sees has Arabic and English**: `tr("…", "…")` on the server and in `app.js`. Arabic is the
  main language: write it naturally (Gulf Arabic, like the rest of the app). Names with an English version go
  through `loc(row, "name")`.
- **Business rules go in `service.py`**, not in `web.py` or the bot handlers, so the app and the bot behave the same.
- **New events** (something others should hear about) go through `hub.py`.
- **Database changes**: new tables in `SCHEMA` with `CREATE TABLE IF NOT EXISTS`; new columns appended to
  `MIGRATIONS`. Never rename or drop a column; the live database must keep working.
- **When you change `webapp/app.js` or `app.css`**: bump `?v=N` in `webapp/index.html` (two places) and in the
  `SHELL` list in `webapp/sw.js`, and bump `CACHE` in `sw.js`. Otherwise phones keep the old copy.
- **Python 3.9**: no `match`, no `X | Y` type unions at runtime.
- Comments explain *why*, in plain English. Match the style of the code around you.
- Add or update tests for every behavior change; `tests/test_web.py` is usually the right place.

## Rules

- **Never commit private data**: `.env`, `*.pem`, databases, logs, member or bill photos, restaurant photos and
  logos, real menus, or anything from the private add-on. `.gitignore` covers them, and CI fails a pull request
  that adds one. Use made-up names, ids and restaurants in tests and examples.
- **The code must work without the private files**: no `foodbot/importer_addon.py`, no photo folders
  (`webapp/dishes`, `covers`, `logos`, `cuisines`), no OCR helper. Show emoji or hide the feature instead.
- Pin any new dependency in `requirements.txt`, and only add one when the standard library can't do it.
- One pull request per feature or fix. Say in it what people will see change in the app.
