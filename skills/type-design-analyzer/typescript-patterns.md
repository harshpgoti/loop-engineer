# TypeScript patterns

Reference for `skills/type-design-analyzer/SKILL.md`: the TypeScript remedy for each axis
finding, with a short example. The ideas hold in any typed language; the syntax here is
TypeScript. Use the repo's own conventions first - `CONTEXT.md` and `DECISIONS.md` win
over this file.

## Invariant Expression

**Model variants as a discriminated union.** A flag plus optional fields allows
combinations that mean nothing (loaded *and* failed). Give each variant a literal tag, and
use one tag name (`kind`, `type` or `tag`) across the codebase.

```ts
// Contradictory states are representable
type Upload = { busy: boolean; url?: string; failure?: string };

// Only real states exist
type Upload =
  | { kind: "pending" }
  | { kind: "done"; url: string }
  | { kind: "failed"; failure: string };
```

**Make every switch exhaustive.** Assign the value to a `never` local in the default arm,
so adding a variant breaks the build at every switch that forgot it.

```ts
function label(u: Upload): string {
  switch (u.kind) {
    case "pending": return "Uploading";
    case "done": return "Ready";
    case "failed": return `Failed: ${u.failure}`;
    default: { const unhandled: never = u; return unhandled; }
  }
}
```

In a switch that returns nothing, keep the same local and discard it with `void unhandled;`.

**Build the shape so the bad value cannot be written.** Prefer a constructive type to a
runtime check every caller repeats: `[T, ...T[]]` for a non-empty list, `[T, T][]` for
pairs, a start plus a duration instead of a start and an end that must stay ordered.

```ts
type NonEmpty<T> = [T, ...T[]];
const hasItems = <T>(xs: T[]): xs is NonEmpty<T> => xs.length > 0;

type Slot = { startsAt: Date; minutes: number };   // no negative slot can exist
```

**Use the simplest type that stays total.** Keep `T[]` while every operation on it works
for an empty list. Strengthen it only where the loose type forces a lie at the call site:
a `!`, an `xs[0] as T`, or a "cannot happen" throw. Returning `T | undefined` is the other
honest signature.

## Enforcement

**External data is `unknown` until parsed.** `JSON.parse` output, RPC and `postMessage`
payloads, file contents, environment variables and database rows enter as `unknown`, never
`any`, and are narrowed before use.

**Brand primitives that mean different things.** Two `string` ids that must not be swapped
get distinct branded types, created only by a guard that checks the value - never by a
bare cast. Follow the repo's brand shape if it has one; otherwise
`string & { readonly __brand: "X" }`.

```ts
type InvoiceId = string & { readonly __brand: "InvoiceId" };

const isInvoiceId = (raw: string): raw is InvoiceId => /^inv_[a-z0-9]{12}$/.test(raw);

function toInvoiceId(raw: string): InvoiceId {
  if (!isInvoiceId(raw)) throw new Error("not an invoice id");
  return raw;   // narrowed by the guard, no cast
}
```

**Let one schema own the shape.** Before writing a property-by-property guard, use the
runtime schema library the repo already has and infer the type from it (`z.infer` in zod,
or that library's equivalent). Do not add a schema dependency for one guard. When the type
must come first, annotate the schema with it (`const s: z.ZodType<Invoice> = ...`) so a
schema that checks less than the type fails to compile. Use `safeParse` where failure is an
expected branch.

**No `as` before validation.** A cast is a claim nobody checked. To remove one, find out
why inference failed: a missing tag (add one), a source type that is too wide such as
`Record<string, unknown>` (narrow it), an unparsed input (parse it with the owning schema),
or a fact the type system cannot express (brand it, or use `satisfies`).

**Narrow in this order**, best first: a tag check, the `in` operator, `typeof` or
`instanceof`, a user-defined guard, and a cast only after validation. A guard must really
check what its name claims (`isX`, `hasX`); a guard that lies hides the bug behind a safe
name, which is worse than a visible cast.

**Prefer `satisfies` to `as` for literals.** It checks the value against the type and keeps
the literal types, where `as` widens them and skips the check.

```ts
const retry = { mode: "backoff", attempts: 3 } satisfies RetryPolicy;  // mode stays "backoff"
```

## Usefulness

**Derive, do not duplicate.** When a `.proto`, OpenAPI, GraphQL schema or migration already
generates a type, build on it with `Pick`, `Omit`, `Parameters`, `ReturnType`, `Awaited` or
`typeof` instead of declaring a parallel interface that drifts (`contract-first`).

**Pass an object, not a row of positional arguments,** when two arguments share a type and
could be swapped unnoticed. Skip this on hot paths - tight loops, per-frame rendering,
tokenizers - where the allocation matters.

## Encapsulation

**Construct through one door.** Export a parse or factory function, not the raw shape, and
hand callers `readonly` arrays and objects so the invariant cannot be broken after
construction.

**Parse at the seam, trust inside.** That door is the seam: validate once where data
enters, into a named domain type, and let the code behind it take the domain type without
re-checking (`skills/codebase-design/SKILL.md`). Wire formats tolerate unknown fields so
older clients survive additions; persisted JSON carries a version, and its parse sits in
one guarded place.

Adapted from pstack/skills/typescript-best-practices/SKILL.md and pstack/skills/typescript-best-practices/references/patterns.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
