import unittest

from src.cart import total


class CartTotal(unittest.TestCase):
    def test_empty_cart_totals_zero_ac_1(self):
        self.assertEqual(0, total([]))


if __name__ == "__main__":
    unittest.main()
