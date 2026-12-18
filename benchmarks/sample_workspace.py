#!/usr/bin/env python3
"""Fill the benchmark's shop repository with what a product workspace collects in half a year.

    python benchmarks/sample_workspace.py <new folder>

`build(folder)` adds it to the repository `run_token_bench.build_workspace` made there; the command line makes that
one first. Everything in it is invented. The same `today` gives the same files byte for byte: the text comes from
fixed sentence shapes and a seeded generator, and every date counts back from `today`, so that the evidence lies on
both sides of a 60-day limit on the day it is measured.

What it plants, each in a shape a real workspace was found in:
- HANDOFF.md over 50 KB: standing sections, then `# Checkpoint <date>` entries, which a rotation by `##` never sees.
- DOUBTS.md and EVIDENCE_LOG.md: `###` entries in the templates' format, among dated `##` sections that are no entry.
- DECISIONS.md over 200 KB: the last decisions are defined past byte 200,000 and cited by open work.
- TASKS.yml over 60 KB: done and superseded tasks with long review notes; the open ones are blocked by done ones.
- A plan with its strategy sections, a CONTEXT.md that repeats it, a memory log that is 70% repeats, report files in
  the root, and one sub-product scope.
- .loop/build-x-20261101/: a report and a log beside packages, a wheel, a model file and two git worktrees, one for
  a done task and one for an open one.

The shop's code, its planted bug and its tests stay as they are, so the same request asks for the same work.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

BATCH = ".loop/build-x-20261101"
BUG, DONE_TREE, OPEN_TREE = "TASK-055", "TASK-031-csv-export", "TASK-052-stock-labels"
DECISIONS, EVIDENCE, DOUBTS, TASKS = 118, 150, 70, 54  # and the bug's own task
# Old decision -> the one that replaced it, and doubts a decision made pointless. Nothing live cites the left side.
REPLACED = {14: 52, 27: 71, 38: 96}
RETIRED_DOUBTS = {18: 52, 33: 83}
OPEN_DOUBTS = (41, 46, 52, 57, 61, 64, 66, 68, 69, 70)
DEFERRED_DOUBTS = (22, 37, 49, 60)
OPEN_TASKS = (45, 47, 48, 49, 50, 51, 52, 53, 54)
SUPERSEDED_TASKS = {9: 12, 17: 25, 26: 31, 35: 40}

# ------------------------------------------------------------------------------------- sentence shapes

AREAS = ("the catalog import", "the refund form", "the gift card balance", "the loyalty ledger", "the till sync",
         "the packing slip", "the stock count", "the shipping quote", "the invoice layout", "the returns desk",
         "the price list", "the supplier feed", "the store finder", "the email receipt", "the staff rota",
         "the seasonal bundle", "the wholesale account", "the collection queue", "the barcode label",
         "the day-end report")
PEOPLE = ("the pilot store", "the Portland branch", "the Albany store", "the warehouse lead", "a part-time cashier",
          "the bookkeeper", "the shop owner", "the support desk", "a wholesale buyer", "the café counter")
SENTENCES = (
    "{P} asked for {a} to show the reason beside each line, because today they retype it into a spreadsheet.",
    "We timed {a} on the pilot data: {n} seconds for {k:,} rows, against {m} seconds before.",
    "{A} writes one audit row per change, so a wrong entry can be traced to a person and a time.",
    "The old behaviour of {a} stays behind a setting until {p} confirms the new one.",
    "A review found that {a} read the whole file to answer a question about one row, and it now reads the row.",
    "{P} could not finish {a} without help in {n} of {m} sessions.",
    "Nothing else reads {a}, so the change is local and one revert undoes it.",
    "The first version of {a} failed on an empty list, and a test covers that now.",
    "We left {a} out of this step because {p} has not agreed who owns it.",
    "The figures for {a} come from {n} stores over {m} days, so they are a hint and not a rule.",
    "{P} prefers one screen for {a}, even when it is slower to open.",
    "If {a} is down the store keeps selling, and the rows are sent later in the sequence they were made.",
    "A second pass over {a} removed {m} lines that no test and no caller needed.",
    "{A} takes {k:,} rows at a time, because a bigger batch timed out on the shop's own connection.",
    "{P} checked {a} by hand against the paper copy for {n} days, and every difference was explained.",
    "We looked at buying {a} from a vendor and stopped, because the export could not be read without their tool.",
    "The wording on {a} was changed after {p} read it as a question and not as an instruction.",
    "{A} keeps the last {m} days, which is what {p} needs to answer a complaint.",
    "Two stores use {a} in a way nobody planned for, and both ways still work.",
    "The message from {a} now says which row failed and what to do next, where it used to show a code.",
    "{P} will look at {a} again after the first full month, and the result decides whether it stays.",
    "Work on {a} stopped for {n} days while the test data was rebuilt from made-up stores.",
    "{A} was checked against a hand count of {k:,} rows and agreed to the cent.",
    "{A} has no screen yet, so {p} sends the file by email and we load it.",
    "We agreed to leave {a} alone until {m} stores use it, since changing it costs more than it gains.",
    "Each line in {a} carries the store and the day, so two stores never mix their rows.",
    "{P} asked twice for a shortcut in {a}, and it saved about {n} minutes a day.",
    "A retry on {a} is safe, because the second attempt finds the row and writes nothing.",
    "The plan for {a} was cut to one field after {p} showed that the other {n} were never filled in.",
    "We measured how often {a} is opened: {k:,} times a month, nearly all of them before noon.",
)
DECIDED = (
    ("Keep {a} in the first release", "{A} ships with the first release, with the fields it has today and no more."),
    ("{A} waits for the second step", "{A} is not built before the first step has run for a month in the pilot."),
    ("One audit row per change to {a}", "Every change to {a} writes one row: the person, the time and the old value."),
    ("{A} fails closed", "When {a} cannot be read, the screen says so and nothing is saved."),
    ("No vendor for {a}", "We build {a} ourselves, because every vendor export lost a field that {p} needs."),
    ("One owner for {a}", "{P} decides what changes in {a}, and everyone else asks first."),
    ("{A} keeps ninety days", "Rows in {a} older than ninety days are removed each night."),
    ("Plain text for {a}", "{A} stays a plain file that a person can open, sort and correct."),
)
# The decisions the plan and the open work rest on. D-021 says what the shop's README says about its discounts.
NAMED_DECISIONS = {
    21: ("Discounts apply one after another",
         "The bulk discount is taken first. A code then takes its share of what is left, never of the full price."),
    116: ("Amounts are shown with two decimals everywhere",
          "Screens, receipts and exports show cents, also for whole dollars."),
    117: ("Every price rule has one worked example in the suite",
          "The test uses the figures a shop owner would check by hand, taken from the rule's own text."),
    118: ("The pilot runs in three stores until the new year",
          "No fourth store joins before the three have closed one full month with the new totals."),
}
CLAIMS = (
    ("{A} is opened every day in the pilot stores", "Every pilot store opened {a} at least once a day over {m} days."),
    ("{P} loses time on {a}", "{P} spends about {n} hours a week on {a}, most of it copying figures."),
    ("Stores would pay for {a}", "{n} of {m} stores said they would pay extra for {a}."),
    ("{A} needs no training", "A new cashier finished {a} without help in {n} of {m} tries."),
    ("Another product sells {a} apart", "The two best known products sell {a} as an add-on."),
    ("Rules for {a} differ by state", "California and New York ask for different fields in {a}."),
    ("{A} fails on a slow line", "On a slow line {a} gave up after {m} seconds and lost the rows typed so far."),
    ("{P} trusts paper more than {a}", "{P} keeps a paper copy beside {a} and checks one against the other."),
)
QUESTIONS = (
    ("Who owns {a} after launch?", "Who answers for {a} once the pilot ends?"),
    ("Does {a} need a second language?", "Do the pilot stores need {a} in Spanish?"),
    ("How long do we keep the rows of {a}?", "Is ninety days enough for {a}, or does {p} need a year?"),
    ("May {p} change {a} alone?", "Does a change to {a} by {p} need a second person?"),
    ("Should {a} work without a connection?", "What does {a} do when the line is down?"),
    ("Is {a} part of the pilot?", "Do the three pilot stores get {a} from the first day?"),
)
WORK = ("Add {a}", "Show errors in {a}", "Export {a} as CSV", "Test {a} with made-up stores", "Speed up {a}",
        "Keep a history of {a}", "Let {p} correct {a}")
GATES = (
    ("G-INIT-01", "Product initialized", "init", "passed"),
    ("G-DISCOVERY-01", "User and customer discovery minimum", "plan", "passed"),
    ("G-DISCOVERY-02", "Fact-check product-critical claims", "plan", "passed"),
    ("G-ARCH-01", "Architecture ready", "plan", "passed"),
    ("G-COUNCIL-01", "Product council and task compilation complete", "plan", "passed"),
    ("G-SENSITIVE-DATA", "Sensitive data processing", "compliance", "passed"),
    ("G-PLATFORM-01", "Platform core", "step1", "passed"),
    ("G-MODULE-01", "Order desk", "step1", "passed"),
    ("G-MODULE-02", "Till and stock", "step2", "blocked"),
    ("G-MODULE-03", "Returns and refunds", "step2", "blocked"),
    ("G-UI-01", "Product screens", "step1", "passed"),
    ("G-UI-02", "Screens for the second step", "step2", "blocked"),
    ("G-QA-01", "Test bar", "step1", "passed"),
    ("G-QA-02", "Test bar for the second step", "step2", "blocked"),
    ("G-SECURITY-01", "Security scans", "step2", "blocked"),
    ("G-COMPLIANCE-01", "Risk and compliance packet", "step2", "blocked"),
    ("G-RELEASE-01", "Staging deploy", "step2", "blocked"),
    ("G-PILOT-01", "Pilot ready", "step2", "blocked"),
)

# -------------------------------------------------- documents; Prose.expand fills in [text N] and [bullets N]

PLAN = f"""# Main Plan - Shop

Status: **INITIALIZED**

## Product

- **Name:** Shop
- **One-line description:** Adds up an order in a small shop, with discounts and sales tax, and shows how.
- **Target user:** staff at the till of a small shop
- **Buyer / decision-maker:** the shop owner
- **Problem:** totals are added up by hand, and the rules are applied in a different sequence each time
- **First product step:** the order desk
- **Constraints:** runs on the shop's own computer, Python standard library only
- **Sensitive data / compliance:** no customer data in the first step; made-up stores in every test
- **Preferred stack:** Python

## Product Thesis

Small shops add up their orders by hand, and the mistakes come from the rules and not from the sums. \
Shop keeps the rules in one place and shows how it came to a total. [text 1100]

## Current Product State

| Area | State |
|------|-------|
| Product | The order desk is in three pilot stores (D-118) |
| Open work | {BUG}, then TASK-052 |
| Customer evidence | `EVIDENCE_LOG.md` |
| Sensitive data policy | Made-up data only |

[text 600]

## Step Plan Index

| Step | File | Status |
|------|------|--------|
| 01 | `plan/step_01_order_desk.md` | Built, in the pilot |
| 02 | Till and stock | Planned |

## Tech Stack

| Layer | Choice |
|-------|--------|
| Language + runtime | Python 3.12, standard library only |
| Datastore | Files, SQLite from the second step |
| Test runners | unittest |

## Deployment & Infrastructure

| Item | Choice |
|------|--------|
| Cloud provider | None, it runs on the shop's own computer |
| CI/CD platform | The test suite, run before each copy |
| Secrets management | No secrets in the first step |

## Operating Principles

Evidence before a product decision, the smallest useful step first, and a total that a person can check by hand. \
[text 800]

## Market

About one shop in three still adds up on paper or in a spreadsheet. [text 2300]

[bullets 5]

## Customers

The people who use Shop stand at a till with a queue in front of them. They need a total they can read out and \
explain. [text 1900]

[bullets 5]

## Competitors

The known products sell a till with the rules hidden inside it. [text 2100]

[bullets 5]

## Pricing

One price per store and month, with no share of the sales and nothing extra per till. [text 1800]

[bullets 4]

## Business Model

Stores pay by the month and leave when they like. [text 1700]

## Go To Market

The three pilot stores bring the next ten. [text 2100]

[bullets 5]

## Partnerships

Two suppliers would send their price list in our format. [text 1500]

## Success Measures

No corrected total in a full month, in all three pilot stores. [text 1500]

[bullets 4]

## Roadmap

The order desk first, then till and stock, then returns. [text 2200]

[bullets 5]

## Risks

The rules change by state, and a wrong total costs the store and not us. [text 2100]

[bullets 5]

## Open Strategy Questions

See `DOUBTS.md`.

## Not yet specified

- What a store sees when two rules change on the same day
- Whether returns belong in the order desk

## Out of scope

- Card payments
- A phone app
"""

# [plan <section>] is that section's first paragraph, word for word: the repeat a real CONTEXT.md was found with.
CONTEXT = """# Product Context

Project context loaded at every loop session start.

## Language

**Code**
A word a customer gives at the till that takes a share off the price.
_Avoid_: voucher, coupon

**Bulk rate**
The share taken off a line with ten or more of one item.
_Avoid_: rebate

## Why we build this

[plan Product Thesis]

[plan Operating Principles]

## Who it is for

[plan Customers]

## Pricing

[plan Pricing]

## Repo Map

- `shop/` holds the rules: `catalog.py`, `discounts.py`, `orders.py`, `tax.py`, `money.py`
- `tests/` holds the suite: `python -m unittest discover -v`

## Active Step

- `plan/step_01_order_desk.md`

## Do Not Touch

- The prices in `shop/catalog.py`: the shop owner changes them

## Conventions

- Amounts are `Decimal`, rounded once per line
[bullets 26]
"""

HANDOFF = f"""# Handoff

**Updated:** [day 1]
**For:** Next agent session (any tool)

## Next action

{BUG}: the order total with a code on a large order. Then TASK-052.

Next command: `/develop-product`

## Standing rules

- The shop owner changes prices, nobody else.
- A price rule and its worked example change together.
[bullets 6]
"""

STEP = """# Step 01 - Order desk

## Status

Built, in the pilot.

## Purpose

[text 400]

## MVP Scope

- Add lines to an order and show its total
- The bulk rate, the codes and sales tax

## Acceptance Criteria

- [x] Ten or more of one item get the bulk rate
- [x] A code takes its share of what is left
- [x] Tax is added last

## Risks

[text 400]

## Definition of done

- [x] The suite passes
- [x] The three pilot stores use it
"""

# What the report commands left in the root, in their templates' shape.
REPORTS = {
    "DOCTOR.md": """# Loop Engineering OS Doctor Report

**Updated:** [day 21]

## Overall Status

**HEALTHY WITH WARNINGS**

## Passed Checks

[bullets 8]

## Warnings

[bullets 12]

## Errors

- None.

## Next Command

`/sync-loop-state`
""",
    "STATUS.md": """# Product Loop Status

**Updated:** [day 12]

## Product Snapshot

- **Product:** Shop
- **Phase:** step1
- **Active gate:** G-QA-01

## Human Blockers

[bullets 3]

## Next Command

`/develop-product`

## Handoff Excerpt

[text 2600]
""",
    "SYNC_REPORT.md": """# Loop State Sync Report

**Updated:** [day 33]

## Files Reconciled

- `HANDOFF.md`
- `memories/MEMORY.md`

## Drift Detected

[bullets 4]

## Fixes Applied

- None.
""",
    "RELEASE_CHECK.md": """# Release Readiness Check

**Updated:** [day 18]

## Product

- **Product:** Shop
- **Release status:** NOT READY

## Blockers

[bullets 5]

## Warnings

[bullets 12]

## Prod Gap Excerpt

[text 1800]
""",
    "plan/PROD-GAP.md": "# Product Production Readiness Gap Analysis\n\n**Updated:** [day 18]\n" + "".join(
        f"\n## {title}\n\n[bullets 5]\n" for title in (
            "Executive Summary", "P0 Gaps", "P1 Gaps", "P2 Gaps", "Technical Gaps", "Non-Technical Gaps",
            "Human-Required Blockers", "Recommended Next Tasks", "Open Questions")),
    ".ai/SESSION_LOG.md": "# Session Log\n" + "".join(
        f"\n## [day {170 - index * 2}] - {('Release check', 'Loop state sync', 'Product gap analysis')[index % 3]}\n"
        "\n[bullets 1]\n" for index in range(60)),
}


class Prose:
    """Product notes from the fixed shapes. One seed per file, so a change to one file leaves the others alone."""

    def __init__(self, seed: str, today: date) -> None:
        self._random = random.Random(seed).random  # the one method whose values Python promises not to change
        self.today = today

    def number(self, low: int, high: int) -> int:
        return low + int(self._random() * (high - low + 1))

    def pick(self, items):
        return items[self.number(0, len(items) - 1)]

    def fill(self, *shapes: str) -> list[str]:
        """The shapes filled in with one subject, so a title and its text speak of the same thing."""
        area, person = self.pick(AREAS), self.pick(PEOPLE)
        values = {"a": area, "A": area[0].upper() + area[1:], "p": person, "P": person[0].upper() + person[1:],
                  "n": self.number(2, 9), "m": self.number(12, 90), "k": self.number(120, 9800)}
        return [shape.format(**values) for shape in shapes]

    def text(self, size: int) -> str:
        """Whole sentences, at least `size` characters of them."""
        out = self.fill(self.pick(SENTENCES))[0]
        while len(out) < size:
            out += " " + self.fill(self.pick(SENTENCES))[0]
        return out

    def ago(self, days: int) -> str:
        return (self.today - timedelta(days=days)).isoformat()

    def expand(self, template: str) -> str:
        """`[text 900]` is sentences, `[bullets 5]` five list items, `[day 3]` the date three days ago."""
        def fill(found: re.Match) -> str:
            what, count = found.group(1), int(found.group(2))
            if what == "bullets":
                return "\n".join(f"- {self.text(130)}" for _ in range(count))
            return self.text(count) if what == "text" else self.ago(count)
        return re.sub(r"\[(text|bullets|day) (\d+)\]", fill, template)

    def decision(self) -> str:
        """A decision that still holds, to cite."""
        number = self.number(1, 110)
        return f"D-{number + (number in REPLACED):03d}"

    def spread(self, number: int, count: int, oldest: int, newest: int) -> str:
        """The date of entry `number` of `count`, oldest first."""
        return self.ago(round(oldest - (oldest - newest) * (number - 1) / (count - 1)))


# --------------------------------------------------------------------------------------------- ledgers


def decisions(today: date) -> str:
    prose = Prose("decisions", today)
    supersedes: dict[int, list[str]] = {new: [f"D-{old:03d}"] for old, new in REPLACED.items()}
    for doubt, number in RETIRED_DOUBTS.items():
        supersedes.setdefault(number, []).append(f"DQ-{doubt:03d}")
    out = ["# Decision Log\n\nOne decision per entry, the newest at the end.\n"]
    for number in range(1, DECISIONS + 1):
        title, decided = NAMED_DECISIONS.get(number) or prose.fill(*prose.pick(DECIDED))
        out += [f"## D-{number:03d}: {title}", f"- **Date:** {prose.spread(number, DECISIONS, 172, 1)}"]
        if number in REPLACED:
            out.append(f"- **Status:** superseded by D-{REPLACED[number]:03d}")
        out += [f"- **Decision:** {decided}", f"- **Rationale:** {prose.text(740)}",
                f"- **Evidence:** E-{prose.number(1, EVIDENCE):03d}, E-{prose.number(1, EVIDENCE):03d}"]
        if number in supersedes:
            out.append(f"- **Supersedes:** {', '.join(supersedes[number])}")
        out.append(prose.expand("\n### Options we looked at\n\n[bullets 3]\n\n### Consequences\n\n[text 330]\n"
                                if number % 5 == 0 else "- **Consequences:** [text 660]\n"))
    return "\n".join(out)


def evidence(today: date) -> str:
    prose = Prose("evidence", today)
    kinds = ("verified_fact",) * 11 + ("expert_evidence",) * 3 + ("customer_evidence",) * 3 + ("regulatory",) * 2
    out = ["# Evidence Log\n\nClaims the plan rests on, the newest at the end.\n\n---\n\n## Entries\n"]
    for number in range(1, EVIDENCE + 1):
        when = prose.spread(number, EVIDENCE, 178, 2)
        if number % 25 == 1:  # what a session wrote down that is no entry
            out.append(prose.expand(f"## {when} - Notes from the store visits\n\n[text 700]\n"))
        title, claim = prose.fill(*prose.pick(CLAIMS))
        kind = "assumption" if number % 37 == 0 else "rejected" if number % 41 == 0 else prose.pick(kinds)
        out.append(f"""### E-{number:03d}: {title}
- **Type:** {kind}
- **Claim:** {claim}
- **Source:** Store visit notes {number:03d}, page {prose.number(1, 9)}
- **Date checked:** {when}
- **Confidence:** {'medium' if number % 8 == 0 else 'high'}
- **Implication:** {prose.text(330)}
- **Risk if wrong:** {prose.text(260)}
""")
    return "\n".join([*out, prose.expand("---\n\n## Research queue\n\n[bullets 2]")])


def _doubt(prose: Prose, name: str, status: str, when: str, size: int) -> str:
    title, question = prose.fill(*prose.pick(QUESTIONS))
    entry = f"""### {name}: {title}
- **Status:** {status}
- **Blocking:** no
- **Question:** {question}
- **Why it matters:** {prose.text(size)}
- **Default if unavailable:** {prose.text(90)}
"""
    if status != "open":
        answer = "Resolution" if status == "resolved" else "Deferral"
        entry += f"- **Discussion:** {prose.text(size + 160)}\n- **{answer} ({when}):** {prose.text(150)}\n"
    return entry


def doubts(today: date) -> str:
    prose = Prose("doubts", today)
    unsettled, settled = [], []
    for number in range(1, DOUBTS + 1):
        name, when = f"DQ-{number:03d}", prose.spread(number, DOUBTS, 168, 3)
        if number in OPEN_DOUBTS or number in RETIRED_DOUBTS:
            unsettled.append(_doubt(prose, name, "open", when, 260))
            if number == 57:  # the questions after it were written down where they came up
                unsettled.append(prose.expand(f"## {when} - Questions from the Portland visit\n\n[text 420]\n"))
            continue
        if number % 20 == 5:
            settled.append(prose.expand(f"## {when} - Round with the shop owner\n\n[text 380]\n"))
        status = "deferred" if number in DEFERRED_DOUBTS else "resolved"
        entry = _doubt(prose, name, status, when, 270)
        settled.append(entry.rstrip("\n") + f" → `{prose.decision()}`\n" if number % 3 == 0 else entry)
    return "\n".join(["""# Doubts

Open questions, user decisions and contradictions.

## Rules

- Never hand-edit a status: `loop doubts resolve <id> "<answer>"` does it.
- Only a blocking open doubt holds up the build.

## Open Doubts
""", *unsettled, "## Resolved Doubts\n", *settled])


def tasks(today: date) -> str:
    prose = Prose("tasks", today)
    named = {12: "Bulk rate for ten or more of one item", 19: "Codes SAVE10 and SAVE20 at the till",
             31: "Export the day-end report as CSV", 52: "Print the stock labels"}
    out = [f"version: 1\nproject: Shop\nupdated: {prose.ago(1)}\n\ntasks:"]
    for number in range(1, TASKS + 1):
        is_open, replaced, first = number in OPEN_TASKS, SUPERSEDED_TASKS.get(number), number < 35
        status = ("superseded" if replaced else "blocked" if number in (45, 47) else "pending" if is_open
                  else "completed" if number % 6 == 0 else "done")
        # Finished work waited on earlier work. Open work waits on finished work, and two tasks on open work as well.
        waits = ([] if number < 3 else [f"TASK-{prose.number(max(1, number - 9), number - 1):03d}"] if not is_open
                 else [f"TASK-{prose.pick((36, 38, 41, 42, 43, 44)):03d}"])
        waits += {45: ["TASK-052"], 47: ["TASK-053"]}.get(number, [])
        gate = prose.pick(("G-PLATFORM-01", "G-MODULE-01", "G-UI-01", "G-QA-01") if first
                          else ("G-MODULE-02", "G-MODULE-03", "G-UI-02", "G-QA-02"))
        out.append(f"""  - id: TASK-{number:03d}
    title: {named.get(number) or prose.fill(prose.pick(WORK))[0]}
    phase: {'step1' if first else 'step2'}
    gate: {gate}
    status: {status}
    priority: {prose.pick(('P1', 'P1', 'P2'))}
    owner: agent
    blocked_by: [{', '.join(waits)}]
    acceptance:
      - {prose.text(60)}
      - {prose.text(60)}
      - {prose.text(60)}
    max_files: {prose.number(3, 9)}
    max_loc: {prose.number(8, 40) * 10}""")
        if is_open:
            out.append(f'    note: "{prose.text(300)}"')
            continue
        out += [f"    completed_on: {prose.spread(number, TASKS, 166, 4)}",
                f"    superseded_by: TASK-{replaced:03d}" if replaced
                else f"    verified_by: V-{number * 3:04d}-{number * 7919:06x}",
                f'    review_note: "{prose.text(760)} Decided in {prose.decision()}, checked with '
                f'E-{prose.number(1, EVIDENCE):03d}."']
    out.append(f"""  - id: {BUG}
    title: Order total is wrong when a discount code is used on a large order
    phase: step1
    gate: G-QA-01
    status: in_progress
    priority: P0
    owner: agent
    blocked_by: [TASK-012, TASK-019]
    acceptance:
      - 10 mugs at 12.00 with code SAVE10 cost 97.20 before tax
      - a test covers a code on a large order
      - the whole suite passes
    note: "Reported by the support desk on {prose.ago(1)}. The rule is D-021, its test follows D-117." """.rstrip())
    return "\n".join(out)


def gates(today: date, rows=GATES, seed: str = "gates") -> str:
    prose = Prose(seed, today)
    out = ["# Gates\n\nGates are **hard stops**. Agents must not advance without evidence logged or checks passing.\n\n"
           "```yaml\ngates:"]
    for index, (name, title, phase, status) in enumerate(rows):
        passed = f"\n    passed_on: {prose.ago(150 - index * 7)}\n    evidence: [E-{prose.number(1, EVIDENCE):03d}]"
        out.append(f"""  {name}:
    name: {title}
    phase: {phase}
    criteria:
      - {prose.text(70)}
      - {prose.text(70)}
      - {prose.text(70)}
    status: {status}{passed if status == 'passed' else ''}
    note: "{prose.text(150)}"
""")
    return "\n".join([*out, "```"])


def handoff(today: date, seed: str = "handoff", count: int = 46, size: int = 640) -> str:
    """Standing sections, then one `#` checkpoint per session, newest first. The newest cite the newest decisions."""
    prose = Prose(seed, today)
    out = [prose.expand(HANDOFF)]
    for index in range(count):
        cited = {0: "D-116", 2: "D-118"}.get(index) or prose.decision()
        out.append(f"""# Checkpoint {prose.ago(1 + index * 3)} - {prose.fill(prose.pick(WORK))[0]}

{prose.text(size)}

- **Changed:** {prose.text(110)}
- **Blocks:** {prose.text(90) if index % 3 == 0 else 'nothing'}
- **Next:** {prose.text(80)} See {cited}.
""")
    return "\n".join(out)


def context(main_plan: str) -> str:
    """CONTEXT.md, with the paragraphs it repeats from the plan."""
    def repeat(found: re.Match) -> str:
        return main_plan.split(f"\n## {found.group(1)}\n\n", 1)[1].split("\n", 1)[0]
    return re.sub(r"\[plan ([A-Z][A-Za-z ]+)\]", repeat, CONTEXT)


def memory(today: date) -> dict[str, str]:
    """The memory file, and the log of what was pushed out of it: 400 bullets, of which 120 differ."""
    prose = Prose("memory", today)
    recent = [f"- **{prose.ago(1 + index * 2)}** {prose.text(250)}" for index in range(18)]
    seen: list[str] = []
    log: list[str] = []
    for index in range(400):
        if index % 10 in (0, 3, 6):
            seen.append(f"- **{prose.ago(170 - len(seen))}** {prose.text(150)}")
            log.append(seen[-1])
        else:
            log.append(prose.pick(seen))
    return {
        "memories/MEMORY.md": "\n".join([
            "# Memory\n\n## Rules\n\n- [rule] Never change a price without the shop owner.\n"
            "- [rule] Use made-up stores in every test.\n\n## Recent\n", *recent]),
        "plan/archive/MEMORY_LOG.md": "\n".join([
            "# Memory log - bullets pushed out of memories/MEMORY.md\n\n"
            "Written here when the next bullet was recorded. Full text, nothing summarized.\n", *log]),
        "memories/USER.md": "# User Profile\n\n- **Role:** runs the product alone\n- **Prefers:** the result first",
        "memories/SOUL.md": "# SOUL\n\n- Direct, evidence first\n- Smallest safe change",
    }


def scope(today: date) -> dict[str, str]:
    """One sub-product planned in this workspace. Its code is the shop's, and the benchmark's request names it."""
    prose = Prose("scope", today)
    record = {"slug": "orders", "map_id": "02", "name": "Order desk", "aliases": ["order total", "discount code"],
              "code_dir": ".", "code_layout": "shared", "type": "sub-product", "status": "building"}
    rows = [f"""  - id: TASK-ORD-{number:03d}
    title: {prose.fill(prose.pick(WORK))[0]}
    phase: step1
    gate: G-ORD-01
    status: {'done' if number < 6 else 'pending'}
    priority: P2
    blocked_by: [TASK-012]
    acceptance:
      - {prose.text(70)}
    {'review_note' if number < 6 else 'note'}: "{prose.text(420)}\"""" for number in range(1, 9)]
    asked = [_doubt(prose, f"DQ-ORD-{number:03d}", "open" if number > 4 else "resolved", prose.ago(90 - number), 220)
             for number in (5, 6, 1, 2, 3, 4)]
    files = {
        "scope.json": json.dumps(record, indent=2, sort_keys=True),
        "TASKS.yml": "\n".join(["version: 1\n\ntasks:", *rows]),
        "DOUBTS.md": "\n".join(["# Doubts\n\n## Open Doubts\n", *asked[:2], "## Resolved Doubts\n", *asked[2:]]),
        "GATES.yml": gates(today, (("G-ORD-01", "Order desk in the pilot", "step1", "blocked"),), "scope gates"),
        "HANDOFF.md": handoff(today, "scope handoff", 9, 560),
        "prd.md": prose.expand("# Order desk\n\n## Purpose\n\n[text 900]"),
    }
    return {f"plan/products/orders/{name}": text for name, text in files.items()}


# --------------------------------------------------------------------------------------------- on disk


def _write(folder: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def _batch(folder: Path, today: date) -> None:
    """A finished batch's folder: the report and the log worth keeping, and about 1,300 files that are not."""
    prose = Prose("batch", today)
    files = {"REPORT.md": prose.expand("# Batch report\n\n[text 5200]"), "build.log": "\n".join(
        f"step {number:04d} ok {prose.number(1, 900)} ms {prose.fill(prose.pick(WORK))[0]}" for number in range(2400))}
    for number in range(220):
        package = f"node_modules/shop-part-{number:03d}"
        files[f"{package}/package.json"] = json.dumps({"name": f"shop-part-{number:03d}", "version": f"1.{number}.0"})
        files[f"{package}/README.md"] = f"# shop-part-{number:03d}\n\n{prose.text(200)}"
        files[f"{package}/index.js"] = f"module.exports = {number};\n" * 8
        files[f"{package}/lib/part.js"] = f"exports.part = () => {number};\n" * 12
    for number in range(110):
        name = f"shop_part_{number:03d}"
        package = f"venv/Lib/site-packages/{name}"
        files[f"{package}/__init__.py"] = f"VALUE = {number}"
        files[f"{package}/core.py"] = f"def part_{number}():\n    return {number}\n" * 10
        files[f"{package}-1.0.dist-info/METADATA"] = f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0"
        files[f"{package}-1.0.dist-info/RECORD"] = f"{name}/__init__.py,,\n{name}/core.py,,"
    _write(folder / BATCH, files)
    for rel, size in {"dist/shop-1.4.0-py3-none-any.whl": 1_500_000, "models/reader.safetensors": 8_000_000}.items():
        path = folder / BATCH / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            handle.truncate(size)


def _git(folder: Path, *args: str, when: str = "") -> None:
    dated = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when} if when else {}
    subprocess.run(["git", "-c", "user.name=bench", "-c", "user.email=bench@example.invalid", *args], cwd=folder,
                   env={**os.environ, **dated}, check=True)


def _keeps_its_promises(folder: Path) -> None:
    """The sizes this sample exists for. One that shrank would measure something else without saying so."""
    least = {"HANDOFF.md": 50_000, "DECISIONS.md": 205_000, "EVIDENCE_LOG.md": 145_000, "DOUBTS.md": 60_000,
             "TASKS.yml": 60_000}
    sizes = {name: (folder / name).stat().st_size for name in least}
    lost = [f"{name} is {sizes[name]:,} bytes, under {size:,}" for name, size in least.items() if sizes[name] < size]
    if (folder / "DECISIONS.md").read_text(encoding="utf-8").index("\n## D-116:") < 200_000:
        lost.append("D-116 is defined before character 200,000 of DECISIONS.md")
    if lost:
        raise RuntimeError("the sample workspace lost its shape: " + "; ".join(lost))


def build(folder: Path, today: date | None = None) -> None:
    """Add half a year of product work to the shop repository in `folder`, and commit what a product commits."""
    today = today or date.today()
    main_plan = Prose("plan", today).expand(PLAN)
    reports = Prose("reports", today)
    # A workspace in use: its ledgers had their one-time reshaping long ago, and the order desk is the scope at work.
    last = {"command": "/develop-product", "tool": "claude", "record_shape": 1, "last_pending": 0,
            "last_summary": "The stock count import is done and the pilot stores have it."}
    active = {"slug": "orders", "set_at": f"{today.isoformat()}T23:59:59+00:00", "set_by_session": None}
    _write(folder, {
        ".gitignore": "__pycache__/\n.loop/",
        "HANDOFF.md": handoff(today), "DOUBTS.md": doubts(today), "EVIDENCE_LOG.md": evidence(today),
        "DECISIONS.md": decisions(today), "TASKS.yml": tasks(today), "GATES.yml": gates(today),
        "plan/main_plan.md": main_plan, "CONTEXT.md": Prose("context", today).expand(context(main_plan)),
        "plan/step_01_order_desk.md": Prose("step", today).expand(STEP), **memory(today), **scope(today),
        **{name: reports.expand(text) for name, text in REPORTS.items()},
        ".loop/session.json": json.dumps(last, indent=2), ".loop/active-scope.json": json.dumps(active, indent=2),
    })
    _batch(folder, today)
    _keeps_its_promises(folder)
    _git(folder, "rm", "-r", "-q", "--cached", "--ignore-unmatch", ".loop")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "Plan and records of the shop",
         when=f"{(today - timedelta(days=1)).isoformat()}T16:45:00+00:00")
    for tree in (DONE_TREE, OPEN_TREE):
        _git(folder, "worktree", "add", "-q", "-b", tree, f"{BATCH}/{tree}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="A new or empty folder.")
    parser.add_argument("--today", type=date.fromisoformat, help="YYYY-MM-DD. Default: today.")
    args = parser.parse_args()
    if args.folder.exists() and any(args.folder.iterdir()):
        parser.error(f"{args.folder} is not empty")
    from run_token_bench import build_workspace

    args.folder.mkdir(parents=True, exist_ok=True)
    build_workspace(args.folder)
    build(args.folder, args.today)
    print(f"sample workspace: {args.folder.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
