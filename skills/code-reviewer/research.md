# Code Reviewer: Why the Pre-Report Gate Works

Read from `skills/code-reviewer/SKILL.md` (Pre-report gate). The evidence behind two of its
rules: a Spec finding at HIGH or above ships with executable evidence, and each finding is
refuted before it is reported.

- **Run the proposed fix as a counterexample.** LLM reviewers systematically judge correct
  code non-conformant, and more detailed review prompts made that worse; running the
  proposed fix as a counterexample removed the error (arXiv:2603.00539). A finding whose
  fix changes nothing observable was not a finding.
- **Refute before reporting.** Adversarial refutation killed 79-83% of candidate defects
  before disclosure (arXiv:2604.19049). Argue the other side of each finding - the default
  `skills/code-reviewer/smells.md` names for a smell, the test that already covers it, the
  documented standard that allows it - and report only what survives.
