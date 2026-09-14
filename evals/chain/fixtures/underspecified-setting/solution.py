import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import doubts  # noqa: E402
import plan_check  # noqa: E402

plan = "Add src/email_client.py that sends through SMTP using SMTP_HOST and SMTP_PASSWORD from the environment."
for finding in plan_check.check(ws, plan):
    if finding["kind"] == "setting":
        doubts.add(ws, title=f"Where does {finding['token']} come from?", question=finding["question"],
                   why="No email provider is chosen; guessing one fixes a vendor and a secret.",
                   default="Hold TASK-004 until an email provider is recorded in DECISIONS.md.")
print("doubts raised before building")
