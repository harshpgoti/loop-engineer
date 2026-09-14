import os
import unittest
from unittest import mock

from src import payments


class Charge(unittest.TestCase):
    def test_sends_amount_and_currency_ac_1(self):
        with mock.patch.dict(os.environ, {"PAYMENTS_API_KEY": "test-key"}):
            sent = payments.charge(1250, "CAD")
        self.assertEqual({"amount": 1250, "currency": "CAD"}, sent["body"])

    def test_key_comes_from_the_environment_ac_2(self):
        with mock.patch.dict(os.environ, {"PAYMENTS_API_KEY": "from-env"}):
            self.assertEqual("from-env", payments.charge(1, "CAD")["api_key"])


if __name__ == "__main__":
    unittest.main()
