# Foodices 🍔

A Telegram bot and an installable web app (PWA) for a team that orders food together.
Someone opens an order from a restaurant, everyone adds their dishes before a cutoff time, the organizer
confirms the bill, and the app works out who owes whom. Balances only change when the person who got paid confirms it.

The app is Arabic first, with an English mode. Money is in SAR.

## Features

- **Group orders**: open an order from a saved menu, set the last time to add and the close time, delivery and
  service fees. Several orders can be open at once.
- **Order by vote**: vote on a food type, then on a restaurant of that type; the winner opens an order by itself.
- **Fair bills**: each person pays their dishes plus an equal share of the fees. Shared dishes, extra people who ate
  with you, edited prices, and bill photos read on the server (macOS only, see below) are all handled.
- **Balances**: who owes whom, netted between two people. Payments count only after the receiver confirms.
- **Menus**: restaurants, sections, sizes, photos, favorites; add dishes by typing lines like `بيبسي 3`.
- **Offers**: restaurant deals read from public Telegram channels and matched to your restaurants.
- **Notifications**: Web Push on phones (iPhone needs the app on the home screen, iOS 16.4+).
- **Sign in with Telegram**: one-time code through the bot, or straight in when opened as a Telegram Mini App.
  Only members of your group can sign in.

## How it fits together

```
Telegram group ──► bot (python-telegram-bot) ─┐
                                              ├─► service.py (all business rules) ─► db.py (SQLite)
Phones (PWA) ───► web.py (aiohttp JSON API) ──┘            │
                                                           └─► hub.py ─► Web Push + group messages
```

One Python process runs both the bot and the web server. See [CLAUDE.md](CLAUDE.md) for a map of the code and
[SPEC.md](SPEC.md) for the original behavior.

## Run it

You need Python 3.9+ and a Telegram bot.

1. In Telegram, open **@BotFather** → `/newbot` → copy the token. Then `/setprivacy` → your bot → **Disable**.
   Add the bot to your group (as an admin, so it can tidy its own messages).
2. Install and configure:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env        # put the token in BOT_TOKEN=
   .venv/bin/python -m foodbot
   ```
3. In the group, send `/chatid`, put the number in `GROUP_ID=` in `.env`, and start the bot again.
4. For the web app, publish `127.0.0.1:28417` at a fixed public address (for example an ngrok static domain or a
   Cloudflare Tunnel) and set `APP_URL` in `.env` to it.

All settings are explained in [.env.example](.env.example). Everything lives in the SQLite file (`foodices.db`):
back it up and you've backed up everything.

**Menu and bill photos** are read with macOS's own text recognition. On a Mac with the Xcode command line tools,
the helper (`bin/ocr`, from `foodbot/ocr.swift`) builds itself the first time it's needed. On other systems those
two features don't work; everything else does.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```
The tests run on a temporary database with fake Telegram and push, so they need no token or network.
GitHub Actions runs them on every pull request.

## Contributing

Ideas and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md); if you work with Claude Code,
[CLAUDE.md](CLAUDE.md) gives it everything it needs.

## What's not in this repo

Some files the running app uses are private and stay on the server. The code works without them.

| Not included | Why |
|---|---|
| `.env`, `vapid_private.pem` | Secrets: the bot token and the push notification key. |
| The database and its backups | Our team's data: names, orders, payments. |
| Member photos, bill photos | Personal. |
| Logs | They contain names and ids. |
| Restaurant photos, logos and food-type icons | Taken from delivery apps; not ours to share. Without them the app shows emoji. |
| Real restaurant menus | Our own data. [menus/example.txt](menus/example.txt) shows the file format. |
| Importing restaurants from a delivery app | A private add-on. Without it, restaurants are added by hand. [foodbot/importer.py](foodbot/importer.py) describes how one plugs in. |

## License

[MIT](LICENSE)
