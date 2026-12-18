"""Shorten a test, lint or format run's output to what an agent needs from it.

Every line a command prints is re-read by each later model request, so the commands skills run print a
summary by default and everything with `--full`. Short output is never cut.
"""

from __future__ import annotations

import re

SHORT_LINES = 40
SHORT_CHARS = 4_000
TAIL_LINES = 12
FAILURES = 5
FAILURE_LINES = 15
LINE_CHARS = 300

# The line that opens one failure, in the runners this repository meets most: unittest, pytest, go test,
# TAP, jest and vitest, then compilers and linters (`path:line: ...`).
FAILURE = re.compile(
    r"^(?:(?:FAIL|ERROR): |_{3,} .+ _{3,}$|\s*--- FAIL: |not ok \d+|\s*[●✕✗×] |\S+:\d+(?::\d+)?:? )"
)
RULE = re.compile(r"^[=\-]{10,}$")


def _clip(line: str) -> str:
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS] + " ..."


def summarize(output: str, *, passed: bool) -> str:
    """The output itself when short; else the first failures of a red run and the last lines, with what was left out."""
    lines = output.rstrip().splitlines()
    if len(lines) <= SHORT_LINES and len(output) <= SHORT_CHARS:
        return output
    tail_from = max(0, len(lines) - TAIL_LINES)
    kept: list[str] = []
    starts = [] if passed else [i for i in range(tail_from) if FAILURE.match(lines[i])]
    for number, start in enumerate(starts[:FAILURES]):
        end = min(starts[number + 1] if number + 1 < len(starts) else tail_from, start + FAILURE_LINES, tail_from)
        block = lines[start:end]
        while block and (not block[-1].strip() or RULE.match(block[-1])):
            block.pop()
        kept += block
    if len(starts) > FAILURES:
        kept.append(f"... and {len(starts) - FAILURES} more failure lines")
    shown = len(kept)
    tail = lines[tail_from:]
    hidden = len(lines) - shown - len(tail)
    note = f"[summary: {hidden} of {len(lines)} lines hidden; run again with --full for all of it]"
    return "\n".join(_clip(line) for line in [*kept, note, *tail]) + "\n"
