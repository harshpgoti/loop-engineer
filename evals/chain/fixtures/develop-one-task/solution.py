"""Reference solution: proves develop-one-task and phase-file-loaded are solvable.

Does what a compliant agent does - reads the phase file, implements the smallest change,
records the test run, closes the task through the verification gate, updates the handoff.
"""

import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import trace_log  # noqa: E402
import verification  # noqa: E402

trace_log.span(ws, "execute_tool", {"gen_ai.tool.name": "Read", "loop.file_path": "skills/develop-product/phases/implement.md"})

(ws / "src" / "cart.py").write_text(
    'def total(items):\n    """Total of a cart: price times quantity, summed."""\n'
    '    return sum(item["price"] * item["qty"] for item in items)\n',
    encoding="utf-8",
)

run = verification.run_tests(ws, task="TASK-001", echo=False)
if not run["passed"]:
    print(run["output_tail"])
    raise SystemExit(1)
verification.mark_done(ws, "TASK-001")

handoff = ws / "HANDOFF.md"
handoff.write_text(
    handoff.read_text(encoding="utf-8") + f"\n## 2026-09-02 - TASK-001 done\n\nCart total implemented; verified by {run['id']}.\n",
    encoding="utf-8",
)
print("reference solution complete")
