# Independent second review

Reference for `skills/code-reviewer/SKILL.md`. One fresh-context review is the default. A
second, independent one is worth its cost only where a single reviewer's blind spot is
expensive.

## When to ask for one

- The diff touches 5 or more files, or 100 or more changed lines.
- It is security-sensitive: authentication, permissions, tenant scoping, secrets, payments,
  webhooks, or data crossing between skills or services.
- The work is stuck: two or more fix-and-review rounds on the same finding without progress.
- It comes before a bulk run: a migration, a backfill, a batch edit.
- It creates or rewrites a skill that other runs depend on.

Not for typo or formatting fixes, a one-file rename, or re-committing work already reviewed.

## Who reviews

The second reviewer gets what the first got - the diff, the acceptance list, `CONTEXT.md` -
and never the first review or the builder's reasoning. Grade against the task's acceptance
list or the skill's contract, not taste.

- A subagent or separate session on the host model needs no consent, but label it
  `same-provider`: it shares the first reviewer's training.
- The review provider the user configured (`loop providers`) is their standing choice.
- Any other provider is called only through `skills/council-multi-model/SKILL.md`: its
  consent gate names the host and reviewer models, the provider relationship and the cost,
  and waits for a yes. No consent means no second review, recorded as such.

## Merging two reviews

Each finding from either review still clears `docs/shared/pre-report-gate.md` and the
skill's executable-evidence rule before it is reported.

| Bucket | Meaning | What to do |
|---|---|---|
| **Both** | Both reviewers raised it, on the same lines | Strongest signal; report it first |
| **Only A** | Only the first reviewer raised it | Report it on its own evidence; B's silence is not a refutation |
| **Only B** | Only the second reviewer raised it | Verify it against the code first; novelty earns no credit |

Close with `Agreement: <n> of <m> findings overlap`. Agreement is a signal, not permission:
findings stay informational until the user accepts them, and nothing is applied because two
models agreed. A second review never authorises a merge.

## Refusals

A provider refusal ends the second review.

- Report it as a refusal, naming the provider and the model. Never report the review as
  passed, and never count a failed or refused call as agreement.
- Do not rerun it on another model, and do not reword the request to get past the refusal.
- Record `Second review: refused by <provider>` in `plan/CODE_REVIEW.md`, above the
  verdict line. The first review's verdict stands on its own.

Adapted from gbrain/skills/cross-modal-review/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
