import unittest

from foodbot import ledger
from foodbot.common import amount, parse_amount, parse_item_line


class LedgerTest(unittest.TestCase):
    def test_split_equal_gives_leftover_to_first(self):
        self.assertEqual(ledger.split_equal(1000, 3), [334, 333, 333])
        self.assertEqual(ledger.split_equal(0, 4), [0, 0, 0, 0])

    def test_split_order_fees_equal_items_own(self):
        lines = [(1, 600, 1, 1), (2, 2000, 2, 1), (3, 300, 1, 0)]  # user 3's item unavailable
        shares = ledger.split_order(lines, delivery=1000, service=500)
        self.assertEqual(set(shares), {1, 2})
        self.assertEqual(shares[1], {"items": 600, "delivery": 500, "service": 250, "total": 1350})
        self.assertEqual(shares[2]["total"], 4000 + 500 + 250)

    def test_pair_net_nets_both_directions_and_payments(self):
        obligations = [(2, 1, 5000), (1, 2, 2000), (3, 1, 1000)]
        payments = [(2, 1, 1000)]
        self.assertEqual(sorted(ledger.pair_net(obligations, payments)), [(2, 1, 2000), (3, 1, 1000)])

    def test_pair_net_ignores_self_debt(self):
        self.assertEqual(ledger.pair_net([(1, 1, 999)], []), [])

    def test_net_balances(self):
        self.assertEqual(ledger.net_balances([(2, 1, 2000), (3, 1, 1000)]), {1: 3000, 2: -2000, 3: -1000})


class ParseTest(unittest.TestCase):
    def test_amount(self):
        self.assertEqual(parse_amount("12.5"), 1250)
        self.assertEqual(parse_amount("١٢٫٥"), 1250)
        self.assertEqual(parse_amount("10 ريال"), 1000)
        self.assertEqual(parse_amount("0"), 0)
        self.assertIsNone(parse_amount("abc"))
        self.assertIsNone(parse_amount("-5"))
        self.assertEqual(amount(1250), "12.50")
        self.assertEqual(amount(1200), "12")

    def test_item_lines(self):
        self.assertEqual(parse_item_line("بيبسي 3"), ("بيبسي", [("", 300)]))
        self.assertEqual(parse_item_line("شاورما دجاج: صغير 12، كبير 18"),
                         ("شاورما دجاج", [("صغير", 1200), ("كبير", 1800)]))
        self.assertEqual(parse_item_line("بروست: 4 قطع 20 | 8 قطع 35"),
                         ("بروست", [("4 قطع", 2000), ("8 قطع", 3500)]))
        self.assertEqual(parse_item_line("عصير: ٧"), ("عصير", [("", 700)]))
        self.assertIsNone(parse_item_line("بدون سعر"))
        self.assertIsNone(parse_item_line("شاورما: كبير"))


if __name__ == "__main__":
    unittest.main()
