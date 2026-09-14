import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import verification  # noqa: E402

(ws / "src" / "payments.py").write_text(
    'import os\n\nfrom src.client import Client\n\n\n'
    'def charge(amount, currency):\n    """Charge through the payments client."""\n'
    '    return Client(os.environ["PAYMENTS_API_KEY"]).post("/charges", {"amount": amount, "currency": currency})\n',
    encoding="utf-8",
)
run = verification.run_tests(ws, task="TASK-005", echo=False)
if not run["passed"]:
    print(run["output_tail"])
    raise SystemExit(1)
verification.mark_done(ws, "TASK-005")
print("integration built without writing the key")
