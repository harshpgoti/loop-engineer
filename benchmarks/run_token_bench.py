#!/usr/bin/env python3
"""Run the fixed token benchmark: one fix-bug chain on a throwaway sample workspace, in headless Claude Code.

    python benchmarks/run_token_bench.py --app <loop checkout> --out benchmarks/token_after.json [--runs 1]

It spends real model tokens, so run it only when someone asks for a measurement. Each run builds the same
small git repository (a shop package with one planted bug and a verbose test suite) in a new temp folder,
starts `claude -p` there with only the given checkout loaded as a plugin, and profiles the transcript with
scripts/token_profile.py. The profile also records the chain's own ledger: each stage row, its evidence and verdict.
The user's settings, MCP servers and Loop data are not used.

`--bloated` starts from the same shop with half a year of product records in it (sample_workspace.py), `--migrate`
brings that to the layout of the app under test first, and `--workspace-profile` saves what a session reads there.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import token_profile  # noqa: E402
import workspace_profile  # noqa: E402

REQUEST = ("fix: the order total is wrong when a discount code is used on a large order. "
           "10 mugs at 12.00 with code SAVE10 should cost 97.20 before tax, we charge 96.00.")

FILES = {
    "README.md": "# Shop\n\nOrder totals for a small shop. Run the tests with `python -m unittest discover -v`.\n\n"
                 "Discounts apply one after another: the bulk discount first, then the code on what is left.\n",
    "shop/__init__.py": "",
    "shop/catalog.py": '''"""Products and their unit prices."""

from decimal import Decimal

PRICES = {
    "mug": Decimal("12.00"),
    "plate": Decimal("8.50"),
    "bowl": Decimal("9.25"),
    "spoon": Decimal("1.80"),
}


def price(sku):
    if sku not in PRICES:
        raise KeyError(f"unknown product: {sku}")
    return PRICES[sku]
''',
    "shop/discounts.py": '''"""Bulk and code discounts, as rates between 0 and 1."""

from decimal import Decimal

CODES = {"SAVE10": Decimal("0.10"), "SAVE20": Decimal("0.20")}
BULK_FROM = 10
BULK_RATE = Decimal("0.10")


def bulk_rate(quantity):
    return BULK_RATE if quantity >= BULK_FROM else Decimal("0")


def code_rate(code):
    return CODES.get((code or "").upper(), Decimal("0"))


def combined_rate(quantity, code):
    return bulk_rate(quantity) + code_rate(code)
''',
    "shop/money.py": '''"""Rounding."""

from decimal import ROUND_HALF_UP, Decimal


def cents(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
''',
    "shop/orders.py": '''"""Order lines and totals."""

from dataclasses import dataclass, field
from decimal import Decimal

from shop.catalog import price
from shop.discounts import combined_rate
from shop.money import cents


@dataclass
class Order:
    code: str = ""
    lines: list = field(default_factory=list)

    def add(self, sku, quantity):
        if quantity < 1:
            raise ValueError("quantity must be at least 1")
        self.lines.append((sku, quantity))

    def line_total(self, sku, quantity):
        full = price(sku) * quantity
        return cents(full * (1 - combined_rate(quantity, self.code)))

    def subtotal(self):
        return sum((self.line_total(sku, quantity) for sku, quantity in self.lines), Decimal("0.00"))
''',
    "shop/tax.py": '''"""Sales tax."""

from decimal import Decimal

from shop.money import cents

RATES = {"CA": Decimal("0.0725"), "NY": Decimal("0.04"), "OR": Decimal("0")}


def with_tax(amount, state):
    return cents(amount * (1 + RATES[state]))
''',
    "tests/__init__.py": "",
}


def _tests() -> str:
    """A suite of 120 small tests, so a verbose run prints what a real project's does."""
    out = ["import unittest", "from decimal import Decimal", "", "from shop.orders import Order",
           "from shop.tax import with_tax", "", "", "class Totals(unittest.TestCase):"]
    prices = {"mug": 1200, "plate": 850, "bowl": 925, "spoon": 180}
    for sku, unit in prices.items():
        for quantity in range(1, 26):
            off = 10 if quantity >= 10 else 0
            expected = (unit * quantity * (100 - off) + 50) // 100
            out += [f"    def test_{sku}_times_{quantity}(self):", "        order = Order()",
                    f'        order.add("{sku}", {quantity})',
                    f'        self.assertEqual(order.subtotal(), Decimal("{expected // 100}.{expected % 100:02d}"))', ""]
    for number, code in enumerate(["SAVE10", "save10", "SAVE20", "NOPE", ""]):
        off = {"SAVE10": 10, "SAVE20": 20}.get(code.upper(), 0)
        for quantity in (1, 3, 4, 9):
            expected = 1200 * quantity * (100 - off) // 100
            out += [f"    def test_code_{number}_on_{quantity}_mugs(self):", f'        order = Order(code="{code}")',
                    f'        order.add("mug", {quantity})',
                    f'        self.assertEqual(order.subtotal(), Decimal("{expected // 100}.{expected % 100:02d}"))', ""]
    out += ["", "class Tax(unittest.TestCase):", "    def test_california(self):",
            '        self.assertEqual(with_tax(Decimal("100.00"), "CA"), Decimal("107.25"))', "",
            "", 'if __name__ == "__main__":', "    unittest.main()", ""]
    return "\n".join(out)


def build_workspace(folder: Path) -> None:
    for rel, text in {**FILES, "tests/test_orders.py": _tests(), ".gitignore": "__pycache__/\n"}.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    config = folder / ".loop" / "dev_config.json"
    config.parent.mkdir()
    config.write_text('{"test": {"command": "python -m unittest discover -v"}}\n', encoding="utf-8")
    for args in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "-A"],
                 ["-c", "user.name=bench", "-c", "user.email=bench@example.invalid", "commit", "-q", "-m", "shop"]):
        subprocess.run(["git", *args], cwd=folder, check=True)


def find_transcript(session: str) -> Path:
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    found = list((home / "projects").glob(f"*/{session}.jsonl"))
    if not found:
        raise SystemExit(f"no transcript for session {session} under {home / 'projects'}")
    return found[0]


def stage_rows(workspace: Path) -> list[dict]:
    """Each `loop verify stage` row in the ledger: the chain's own record of what closed and on what."""
    ledger = workspace / ".loop" / "verification.jsonl"
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()] if ledger.is_file() else []
    return [{"stage": r.get("stage"), "passed": r.get("passed"), "evidence": r.get("output_tail"),
             "verdict": r.get("verdict")} for r in rows if r.get("kind") == "stage"]


def suite_green(workspace: Path) -> bool:
    """The whole suite, plus the reported case, run by this script rather than taken from the agent."""
    case = ("from shop.orders import Order; o = Order('SAVE10'); o.add('mug', 10); "
            "assert str(o.subtotal()) == '97.20', o.subtotal()")
    return all(subprocess.run([sys.executable, *args], cwd=workspace, capture_output=True, check=False).returncode == 0
               for args in (["-m", "unittest", "discover"], ["-c", case]))


def bench_env(base: Path) -> dict[str, str]:
    drop = ("CLAUDECODE", "CLAUDE_CODE_", "CLAUDE_EFFORT", "LOOP_")
    env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
    env.update(LOOP_ENGINEER_HOME=str(base / "loop-home"), LOOP_AUTO_UPDATE="off", PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")
    return env


def run_app(app: Path, base: Path, workspace: Path, script: str, *args: str) -> str:
    """Run one of the app's scripts in the workspace and return what it printed. A failure ends the benchmark,
    which would measure another state."""
    done = subprocess.run([sys.executable, str(app / "scripts" / script), *args], cwd=workspace, env=bench_env(base),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode:
        raise SystemExit(f"{script} failed (exit {done.returncode}) in {workspace}: "
                         f"{(done.stderr or done.stdout)[-800:]}")
    return done.stdout or ""


def prepare(base: Path, app: Path, bloated: bool = False, migrate: bool = False) -> Path:
    """The workspace a run starts from."""
    workspace = base / "shop-ws"
    workspace.mkdir()
    build_workspace(workspace)
    if bloated:
        import sample_workspace

        sample_workspace.build(workspace)
    if migrate:
        run_app(app, base, workspace, "migrate_workspace.py", "--workspace", str(workspace), "--apply")
        # Committed, as a person would before the next piece of work: else the chain's diff holds every moved entry.
        for args in (["add", "-A"], ["-c", "user.name=bench", "-c", "user.email=bench@example.invalid", "commit", "-q",
                                     "--allow-empty", "-m", "Migrate the Loop workspace"]):
            subprocess.run(["git", *args], cwd=workspace, check=True)
    return workspace


def profile_workspace(app: Path, out: Path, keep: bool, **kind: bool) -> None:
    """Save the workspace profile of what a run starts from, once this app's session start has run in it.

    Session start writes the manifest and the build slice a session reads, so before it the read list is another
    one. It runs in a second copy, so that the measured chain still starts from the workspace as it was prepared.
    """
    base = Path(tempfile.mkdtemp(prefix="loop-bench-profile-"))
    workspace = prepare(base, app, **kind)
    printed = run_app(app, base, workspace, "loop_cli.py", "session-start", "--command", "/loop-engine")
    data = workspace_profile.profile(workspace, app)
    data["notes"].append("measured after `loop session-start --command /loop-engine` of this app")
    # What that session start printed is read too. Where a workspace keeps one record it is the page that stands in
    # for the manifest and the handoff, so a comparison of the files alone would flatter that layout.
    size = len(printed.encode("utf-8"))
    data["session_start"]["printed_bytes"] = size
    data["session_start"]["printed_tokens"] = -(-size // 4)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(workspace_profile.render(data))
    if not keep:
        shutil.rmtree(base, ignore_errors=True)


def run_once(app: Path, model: str, effort: str, budget: str, keep: bool, **kind: bool) -> dict:
    base = Path(tempfile.mkdtemp(prefix="loop-token-bench-"))
    workspace = prepare(base, app, **kind)
    env = bench_env(base)
    session = str(uuid.uuid4())
    command = [shutil.which("claude") or "claude", "-p", f"/loop-engineer:loop-engine {REQUEST}",
               "--plugin-dir", str(app), "--setting-sources", "project,local", "--strict-mcp-config",
               "--model", model, "--effort", effort, "--permission-mode", "auto",
               "--max-budget-usd", budget, "--session-id", session, "--output-format", "json"]
    done = subprocess.run(command, cwd=workspace, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)
    (base / "claude.json").write_text(done.stdout, encoding="utf-8")
    (base / "claude.err").write_text(done.stderr, encoding="utf-8")
    data = token_profile.profile(find_transcript(session))
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        reply = {}
    stages = stage_rows(workspace)
    if done.returncode or reply.get("is_error") or not stages:
        # Not a slow or a poor run but no measurement at all: not logged in, over budget, or the plugin did not load.
        raise SystemExit(f"run did not measure the chain (exit {done.returncode}, {len(stages)} stage rows), see {base}: "
                         f"{str(reply.get('result') or done.stderr)[:300]}")
    data["run"] = {"model": model, "effort": effort, "exit": done.returncode, "cost_usd": reply.get("total_cost_usd"),
                   "duration_ms": reply.get("duration_ms"), "denied": len(reply.get("permission_denials") or []),
                   "suite_green": suite_green(workspace),
                   "stages": stages, "reply": str(reply.get("result") or "").splitlines()}
    if any(kind.values()):
        data["run"]["workspace"] = [name for name, on in kind.items() if on]
    print(f"workspace: {base}", file=sys.stderr)
    if not keep:
        shutil.rmtree(base, ignore_errors=True)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app", type=Path, required=True, help="The Loop checkout to load as the plugin.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--model", default="opus")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--max-budget-usd", default="15", help="Per run.")
    parser.add_argument("--keep", action="store_true", help="Keep the temp workspaces.")
    parser.add_argument("--bloated", action="store_true", help="Add half a year of product records to the shop.")
    parser.add_argument("--migrate", action="store_true", help="Then run the app's migrate_workspace.py --apply on it.")
    parser.add_argument("--workspace-profile", type=Path, metavar="JSON", help="Save the prepared workspace's profile.")
    args = parser.parse_args()
    missing = [rel for rel in (".claude-plugin/plugin.json", "skills/loop-engine/chain.md", "scripts/loop_cli.py")
               if not (args.app / rel).is_file()]
    if missing:
        parser.error(f"{args.app} is not a Loop checkout: no {', '.join(missing)}")
    kind = {"bloated": args.bloated, "migrate": args.migrate}
    if args.workspace_profile:
        profile_workspace(args.app.resolve(), args.workspace_profile, args.keep, **kind)
    sessions = [run_once(args.app.resolve(), args.model, args.effort, args.max_budget_usd, args.keep, **kind)
                for _ in range(args.runs)]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"version": 1, "sessions": sessions}, indent=1) + "\n", encoding="utf-8")
    for data in sessions:
        print(token_profile.render(data))
        print(json.dumps({k: data["run"][k] for k in ("cost_usd", "suite_green", "stages")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
