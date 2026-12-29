# Foodices Bot — Spec

Telegram bot for a ~20-person company group that orders food together, usually daily.
Everything happens inside the group chat. Bot language: **Arabic**. Currency: **SAR**.
Stack: Python + python-telegram-bot + SQLite. Runs on a laptop for now.

## Restaurants & menus
- Anyone in the group can add restaurants and menu items, edit them and delete them (`/menu`).
- An item has one price, or several sizes/variants (e.g. small 12 / large 18).
- Items are added as text, one per line:
  - `بيبسي 3`
  - `شاورما دجاج: صغير 12، كبير 18`
  - Re-sending an existing item name replaces its prices.

## Order lifecycle
1. **Open** — anyone starts an order from a restaurant (`/new`). Several orders can be open at the same time.
   The creator sets:
   - **Add-cutoff**: after it, nobody can add, edit or leave.
   - **Close deadline**: ≥ add-cutoff. The order closes automatically then; the creator can close early.
   - **Delivery fee**: free or an amount.
   - **Service fee**: free or an amount.
   - No tax.
2. **Join** — anyone joins by adding items from the saved menu: variant, quantity, optional note,
   or an off-menu custom item with its own price. Before the add-cutoff each person can change quantities,
   remove items, or leave. A reminder is posted 10 minutes before the add-cutoff.
3. **Locked / closed** — after the add-cutoff the creator calls the restaurant. The creator can
   change item prices, mark items unavailable, change fees, or cancel the whole order (nothing charged).
4. **Finalize** — the creator approves the bill. Per person:
   `share = own items + delivery ÷ participants + service ÷ participants`
   (participants = people with at least one available item; leftover halalas go to the first people).
   The creator paid the restaurant, so every other participant now owes the creator their share.

## Opening an order by vote (`/vote`)
A second way to open an order; `/new` still works as before.
- Each restaurant has a **food type** (برجر, شاورما, …), set in `/menu` → 🏷 or with `| نوع: ...` in a menu file.
  Restaurants without a type are grouped as "أخرى".
- The organizer sets four times: food-type vote length, restaurant vote length, time to add items once
  the order opens, and how long after that the order closes.
- **Round 1** — everyone votes on a food type (one vote each, can change it). **Round 2** — vote on a
  restaurant of the winning type; skipped if that type has one restaurant.
- A round ends at its deadline, or earlier when the organizer taps ⏭. Most votes wins.
  **Tie** → a new round between the tied options only; if that ties again, the bot picks at random.
  No votes → the vote is cancelled.
- The winner opens a normal order (organizer = creator, fees free; set real fees in 🧾 edit bill),
  and the bot tags everyone who voted. One vote runs per group at a time; `/vote` re-posts it.

## Money
- Each person has a **net balance** (+ owed to them / − they owe) and a **detailed list** of who owes whom.
  Debts between two people are netted (if A owes B 30 and B owes A 10 → A owes B 20).
- **Payments only count after the receiver confirms.** The payer taps "💸 I paid X" → a message asks X to
  confirm ✅ / reject ❌. Balances change only on ✅. The receiver can also record "📥 received from Y" directly.
- A payment can't exceed what is currently owed (minus payments still waiting for confirmation).

## Reminders & reports
- Cutoff reminder 10 minutes before the add-cutoff.
- Daily debt reminder (Sun–Thu, 10:00 Riyadh time by default) mentioning everyone with a negative balance.
- `/history` — last 10 finalized orders, with your share.
- `/month` — this month's summary: orders, total spend, spend per person, top restaurants.
  Last month's summary is posted automatically on the 1st.
