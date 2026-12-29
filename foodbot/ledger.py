"""Pure money logic. All amounts are integer halalas (1 SAR = 100)."""
from collections import defaultdict


def split_equal(total, n):
    """Split total into n integer parts; leftover halalas go to the first parts."""
    base, rest = divmod(total, n)
    return [base + (1 if i < rest else 0) for i in range(n)]


def split_order(lines, delivery, service):
    """lines: iterable of (user_id, unit_price, qty, available[, partners]).
    `partners`: people sharing that dish; its price is split equally between them and the owner.

    Returns {user_id: {"items", "delivery", "service", "total"}} for everyone
    with at least one available item. Fees are split equally between them.
    """
    items = defaultdict(int)
    for line in lines:
        uid, price, qty, available = line[:4]
        if available:
            eaters = [uid] + [u for u in (line[4] if len(line) > 4 else ()) if u != uid]
            for u, part in zip(eaters, split_equal(price * qty, len(eaters))):
                items[u] += part
    users = sorted(items)
    if not users:
        return {}
    d = split_equal(delivery, len(users))
    s = split_equal(service, len(users))
    return {
        u: {"items": items[u], "delivery": d[i], "service": s[i], "total": items[u] + d[i] + s[i]}
        for i, u in enumerate(users)
    }


def split_shared(users, total, delivery, service):
    """Headcount order: the bill total and fees are all split equally between users."""
    users = sorted(set(users))
    if not users:
        return {}
    t = split_equal(total, len(users))
    d = split_equal(delivery, len(users))
    s = split_equal(service, len(users))
    return {
        u: {"items": t[i], "delivery": d[i], "service": s[i], "total": t[i] + d[i] + s[i]}
        for i, u in enumerate(users)
    }


def pair_net(obligations, payments):
    """Net debts between each pair of people.

    obligations: (debtor, creditor, amount) from finalized orders.
    payments: confirmed (payer, payee, amount).
    Returns a list of (debtor, creditor, amount > 0).
    """
    net = defaultdict(int)  # (low, high) -> amount low owes high

    def add(a, b, amount):
        if a == b:
            return
        if a < b:
            net[(a, b)] += amount
        else:
            net[(b, a)] -= amount

    for debtor, creditor, amount in obligations:
        add(debtor, creditor, amount)
    for payer, payee, amount in payments:
        add(payer, payee, -amount)

    result = []
    for (a, b), v in net.items():
        if v > 0:
            result.append((a, b, v))
        elif v < 0:
            result.append((b, a, -v))
    return result


def net_balances(pairs):
    """{user_id: balance}; positive = others owe them, negative = they owe."""
    bal = defaultdict(int)
    for debtor, creditor, amount in pairs:
        bal[debtor] -= amount
        bal[creditor] += amount
    return dict(bal)
