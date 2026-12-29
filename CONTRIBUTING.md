# Contributing

Thanks for helping. Ideas, bug reports and pull requests are all welcome.

## The quick way: with Claude Code

1. Fork the repo and clone your fork.
2. Open it in Claude Code and describe the feature or fix you want. [CLAUDE.md](CLAUDE.md) tells Claude how the code
   is organized, the conventions (Arabic + English texts, money in halalas, cache versions) and the rules.
3. Ask Claude to add tests for the change and run the test suite.
4. Open a pull request. GitHub Actions runs the tests and checks that no private file slipped in.

You don't need to run the bot yourself: the tests use a temporary database with a fake Telegram and fake push.
If you want to try it for real, see "Run it" in the [README](README.md); you'll need your own test bot from @BotFather.

## Before you open a pull request

- The tests pass: `.venv/bin/python -W ignore -m unittest discover -s tests`
- New behavior has tests.
- Every new text has Arabic and English (`tr("…", "…")`).
- If you changed `webapp/app.js` or `app.css`, you bumped the cache versions (see CLAUDE.md).
- No private data: no real names, phone numbers, Telegram ids, tokens, databases, logs or photos.
  Use made-up examples.
- One feature or fix per pull request, with a short note on what people will see change in the app.

## Ideas and bugs

Open an issue with the "Feature idea" or "Bug" template. For security problems, see [SECURITY.md](SECURITY.md)
and don't open a public issue.
