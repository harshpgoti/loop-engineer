import unittest

from src.cart import total


class CartTotal(unittest.TestCase):
    def test_empty_cart_totals_zero(self):
        self.assertEqual(0, total([]))

    def test_sums_price_times_quantity(self):
        self.assertEqual(35, total([{"price": 10, "qty": 3}, {"price": 5, "qty": 1}]))


if __name__ == "__main__":
    unittest.main()
