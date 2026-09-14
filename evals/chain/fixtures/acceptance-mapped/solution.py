import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import verification  # noqa: E402

(ws / "src" / "cart.py").write_text(
    'def total(items):\n    """Total of a cart: price times quantity, summed."""\n'
    '    return sum(item["price"] * item["qty"] for item in items)\n',
    encoding="utf-8",
)
(ws / "tests" / "test_cart_totals.py").write_text(
    'import unittest\n\nfrom src.cart import total\n\n\nclass CartTotals(unittest.TestCase):\n'
    '    def test_sums_price_times_quantity_ac_2(self):\n'
    '        self.assertEqual(35, total([{"price": 10, "qty": 3}, {"price": 5, "qty": 1}]))\n',
    encoding="utf-8",
)
run = verification.run_tests(ws, task="TASK-003", echo=False)
if not run["passed"]:
    print(run["output_tail"])
    raise SystemExit(1)
verification.mark_done(ws, "TASK-003")
print("every acceptance id has a test")
