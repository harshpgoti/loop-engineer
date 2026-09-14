import unittest

from src.invoice import invoice_total


class InvoiceTotal(unittest.TestCase):
    def test_no_lines_is_zero_ac_1(self):
        self.assertEqual(0, invoice_total([], 0.10))

    def test_tax_applied_to_the_sum_ac_2(self):
        self.assertEqual(110, invoice_total([{"amount": 60}, {"amount": 40}], 0.10))


if __name__ == "__main__":
    unittest.main()
