# Pre-publish check

Reference for `skills/security-compliance/SKILL.md`. Read it before anything leaves the team:
open-sourcing a repo, a data room or docs for investors, a bundle for a vendor or auditor, a
shared page. A clean working tree is not a clean share.

## Choose the mode first

| Mode | What it does | When |
|---|---|---|
| Report-only (default) | Scans and writes findings. Edits nothing, pushes nothing | Always first; also the periodic re-audit |
| New export (preferred) | Copies only what will be shared into a private staging folder, sanitizes it there, and publishes a fresh repo or bundle with no history | A new public repo or a share pack |
| Fix the existing repo | Rewrites the history of a repo that already leaked | Last resort, only with the user's explicit approval |

A new export is cheaper than a history rewrite and leaves the original intact. A history rewrite
and the force-push after it are a person's decision and a person's step: the agent prepares the
plan and stops, and the guard hook blocks both for the agent (`docs/shared/stop-rollback.md`).
An unattended run never does either.

## Strip and keep

| Strip | Keep |
|---|---|
| Secrets: keys, tokens, passwords, connection strings, private certificates | Public endpoints and documented setting names |
| Compensation, equity, offer terms, cap-table detail | Roles, titles, and work contacts people chose to publish |
| Performance, ratings, retention or departure talk, management notes | What people build: projects, contributions, launches |
| Personal data: personal phone, home address, health, family, legal matters | Public career history and professional views |
| Customer or patient names, tenant ids, real records | Synthetic or de-identified fixtures |
| Internal politics and candid opinions about people or vendors | Decisions and their reasons, stated as facts |
| Internal metadata: front matter, internal links and paths, source citations, comments, workspace memory (`.loop/`) and plan files the user did not choose | External links and the content itself |

## Scan wider than the tree

- Scan every branch, tag and stash, the full history, CI logs and artifacts, issue and PR
  attachments, release assets and generated files. A pass over the working tree certifies only
  the tree.
- Read-only examples: `git log --all -p -S '<term>'`; `git tag -l`; `git stash list`, then
  `git stash show -p stash@{N}` for each entry; a secret scanner such as `gitleaks detect` if it
  is installed.
- Patterns triage; reading every shipped file decides. A regex does not judge what is sensitive.
- Trust an empty scan only after a positive control: pick a string you know is present, confirm
  the same scan finds it, then trust the empty result for the real terms. A scan that misses its
  control is an error, not a pass.
- Audit or explicitly exclude non-text files (PDFs, images, spreadsheets, notebooks with
  outputs). Nothing is waved through because it is binary.

## A leaked secret

Rotate it first, before any cleanup. Removing it from history does not un-leak it: clones,
forks, caches and CI logs keep copies. Record the rotation, then choose the mode.

## Exporting

- Stage in a private folder (owner-only permissions) outside the repo. Copy only the files on an
  explicit list; refuse symlinks and paths that leave the root.
- Sanitize 3-5 files first and read them, then do the rest.
- After review, record a SHA-256 hash of each staged file, and verify the hashes again just
  before export, so nothing changes after it was reviewed.
- Strip internal metadata on the way out and fail closed: a section, fence or comment that
  never closes drops everything after it, and a file whose front matter does not parse is
  refused rather than published as it is.
- Confirm the target repo or folder is empty before the first push. Pushing, publishing and
  sharing a link need approval (`AGENTS.md` #5): show the target, its visibility, the file
  count and the scan results, then wait.
- A password for an encrypted share travels by a different channel than the link.

## Report

- The mode, what was scanned (refs, history depth, logs) and what was not.
- Findings by severity, each with its location (ref, commit, path) and evidence. Never quote the
  secret value itself.
- The positive-control result, and the rotations done or still needed.
- The verdict: safe to share, safe after the listed fixes, or not safe.

Adapted from gbrain/skills/company-brainify/SKILL.md, gbrain/skills/company-brainify/HISTORY-PURGE.md and gbrain/skills/publish/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
