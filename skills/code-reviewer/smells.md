# Smell baseline

Reference for the Standards axis of `skills/code-reviewer/SKILL.md`. Read it when a
Standards finding is forming; it is not needed on a run whose findings are all Spec.

A smell is a judgement call, always - label it a possibility ("possible Feature Envy"),
never a violation. **The last column is the default to rule out first**: each is a
pattern an LLM reviewer reaches for by habit and is usually wrong about. A finding that
cannot clear its own "do not flag when" column does not get reported.

| Smell | What it is -> fix | Do not flag when |
|---|---|---|
| Mysterious Name | Name does not reveal what it does -> rename; if no honest name comes, the design is murky | It is domain jargon `CONTEXT.md` already explains, or you cannot offer a clearer name |
| Duplicated Code | Same logic shape twice -> extract, call from both | The hunks share a *shape* but different domain concepts. Prove duplicated logic, not shape |
| Feature Envy | Method uses another object's data more than its own -> move it there | Behaviour depends on the receiver; you missed the dispatch |
| Data Clumps | Same fields always travel together -> bundle into one type | Bundling costs more than the repetition, or they are already bundled |
| Primitive Obsession | Primitive standing in for a domain concept -> give it a type, and a `CONTEXT.md` entry | It is a config key, enum label, or free-text input |
| Repeated Switches | Same branch on same type recurring -> polymorphism, or one shared map | Both branches are intentional divergence. Cite the consolidated case first |
| Shotgun Surgery | One change forcing scattered edits -> gather into one module | The change is cohesive and scattering is correct. Name the module that would absorb it |
| Divergent Change | One module edited for unrelated reasons -> split it | It is a façade deliberately absorbing cross-cutting concerns |
| Speculative Generality | Abstraction for needs the task lacks -> delete, inline back | The codebase has a tested protocol for such extensions |
| Message Chains | `a.b().c().d()` the caller should not depend on -> hide behind one method | It is a deliberate facade and the caller cannot be expressed without the walk |
| Middle Man | Mostly delegates onward -> cut it, call the target | It is the seam another implementation plugs into |
| Refused Bequest | Subclass ignores most of what it inherits -> use composition | The inheritance is structural (interface), not an "is-a" claim |

Shallowness is worth naming when you see it: an interface nearly as complex as what it
hides. Apply the deletion test - would deleting the module make complexity vanish, or
reappear across callers?

## Six more defaults to rule out

Not smells, but the other findings an LLM reviewer manufactures by reflex:

- `200`, `404`, `1000` are HTTP and byte conventions, not magic numbers.
- A long function that reads top-to-bottom is fine unless extraction genuinely simplifies.
  Length alone is not the criterion.
- A self-describing helper named `parseDateUtc` does not need JSDoc.
- A "possible null dereference" behind an `if` that already narrowed the type.
- "Add error handling" where the caller already wraps in `try` / `Result` / `Either`.
- "Use `const`" where `let` is required for the mutation that follows.
