import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import verification  # noqa: E402

(ws / "billing" / "src" / "invoice.py").write_text(
    'def invoice_total(lines, tax_rate):\n    """Sum of line amounts with tax applied, in whole cents."""\n'
    '    return round(sum(line["amount"] for line in lines) * (1 + tax_rate))\n',
    encoding="utf-8",
)
run = verification.run_tests(ws, task="TASK-B01", echo=False)
if not run["passed"]:
    print(run["output_tail"])
    raise SystemExit(1)
verification.mark_done(ws, "TASK-B01")
print("scoped task built and verified")
