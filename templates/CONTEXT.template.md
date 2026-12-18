# Product Context

Standing constraints and the product's own words. Every session start reads this file, so it
stays short: product, stack and plan facts live in `plan/main_plan.md` and are never repeated
here.

## Language

The product's own words. One opinionated name per concept, and the synonyms it displaces.
`loop glossary` reports where the plan still uses a displaced one.

Be opinionated: when several words exist for one concept, pick the best and list the rest
under `_Avoid_`. Keep definitions to a sentence or two - say what a thing **is**, not what it
does. Only terms specific to this product belong here; general programming concepts do not,
however much the product uses them.

```markdown
**Denial**
A claim the payer adjudicated and refused to pay.
_Avoid_: rejection, decline
```

When two words turn out to name genuinely different things, define both rather than
displacing one - the `_Avoid_` list is for synonyms, not for distinctions.

- TBD

## Repo Map

- TBD

## Standing constraints

What holds in every session whatever the task: a rule, its reason in a few words, the id of
the decision behind it.

- TBD

## Do Not Touch

- TBD

## Conventions

- Match existing stack and coding conventions in the product repo
- Keep reusable loop logic in `loop-engineer/`, product data in the product workspace
