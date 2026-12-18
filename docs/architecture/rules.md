# Rules and explanations

Issue #22, ADR 0006. Code: `api/app/rules/__init__.py`. Parameters: [parameters.md](parameters.md).

A rule is a typed Python function, registered with everything a hearing officer needs to know
about it:

```python
@rule(
    id="snap.gross_income_test", version=1, program=Program.SNAP,
    citation=Citation(source="7 CFR 273.9(a)(1)", url="https://www.ecfr.gov/current/title-7/section-273.9"),
    effective=date(2008, 10, 1), relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={"SNAP-GI-01": "Gross income is over the limit"},
)
def gross_income_test(ctx: RuleContext, hh: SnapHousehold) -> Criterion:
    """Gross income is at or under the limit"""          # the title shown in explanations
    income = ctx.input("gross_income", hh.gross_income, hh.source,
                       verification=hh.verification, verify=True, fact_id=hh.fact_id)
    limit = ctx.parameter("snap.gross_income_limit")     # dated, cited, from the parameter store
    return ctx.compare(income, "<=", limit, reason_fail="SNAP-GI-01")
```

## Versions and the relevant date

- **Versions:** a law change is a new version of the rule with its own `effective`/`until`
  dates. Versions of one rule may not overlap in time, and must stay in one program.
  - Correcting a rule is not a law change: it keeps its version when every stored determination
    of it still replays identically. That holds when none is stored yet (`magi.retroactive_month`,
    #284), or when a new input defaults to what the rule did before.
  - Otherwise, ask before changing a version in force.
- **Relevant date:** each rule declares which date governs it: benefit month, application date,
  renewal date or month of service.
- **Selection:** the `Evaluator` picks both the rule version and every parameter by that date,
  never today's date. `ctx.apply(other_rule, ...)` evaluates a sub-rule by *its* own relevant
  date.

So one determination can apply, for example, the residency rule as of the application date and
the income test as of the benefit month.

`ctx.date(kind)` reads another date of the same evaluation. For example, the retroactive-month
rule is keyed to the application date but also reads the benefit month. It raises `RuleError`
when the evaluation lacks that date.

## Outcomes

| Outcome | Meaning |
|---|---|
| `pass` / `fail` | Decided on accepted data |
| `unknown` | An input the rule needs is missing |
| `pending_verification` | Decided only on inputs marked `verify=True` whose status is not yet verified, reasonably compatible or not required; provisional either way |

How outcomes combine:

- **`all_of`:** fail beats unknown, which beats pending, which beats pass.
- **`any_of`:** the reverse order.
- **Derived values:** a value from `ctx.derive(...)` is missing if any of its sources is missing,
  and unverified if any of them is unverified.

## Reason codes

A rule declares its reason codes and their meanings. Using an undeclared code is an error, and
so is giving one code two meanings across rules.

- **Where they appear:** only on decided pass or fail nodes. A pending result gives none.
- **`reason_codes()`:** returns the codes of the steps that led to the overall outcome. A step
  that failed inside one that passed anyway is left out, so a failed alternative never explains
  a result.
- **Notices:** they are built from these codes (Phase 6).

## The explanation trace

Every evaluation returns a `Criterion` tree. Each rule's node records:

- the rule id and version;
- its citation;
- the relevant date and the date used;
- every input, with its evidence source, verification status and fact id;
- every parameter value, with its citation and period.

Leaf nodes record the comparison made (`"1250.50 < 1200"`). `to_dict()` is the stored, JSON
form. #23 persists it with:

- the git commit;
- `REGISTRY.fingerprint()`, a hash of every rule's declaration;
- the parameter snapshot hash.

Together these let a determination be replayed exactly.

## Open facts

`facts_needed(trace)` and `facts_to_verify(trace)` list what keeps a rule from deciding (#113).
Each is a fact name, the person it is about, and the evidence row when there is one.

- **Only what could change the result.** Steps that are already decided are not followed. Where a
  value is worked out from others, the open ones among those are listed instead.
- **Who it is about:** a rule about one person records them as the input `person`. An input about
  one of several people is named `name[person]`, and one about an item in a list `name[0]`. What
  such a value is worked out from is about the same person, unless its own name says otherwise.
- **Unanswered is `None`,** never a default. Write a rule so that one known answer that settles a
  step is enough, whatever else is missing.
- **In `any_of`, a step that waits for verification is enough,** so the other alternatives are not
  asked about. If what is on record would fail it, such as a "no" that another source
  contradicts (`would_fail`), it is not enough, and the others are asked about too.
- **Answers with records of their own:** `ctx.answer(name, value, source, evidence, helps=...)`
  reads an answer together with the record it comes from (`evidence[name]`, a `Recorded`). It has
  to be verified only if it helps the person, or if another source contradicts it.

## Steps that rest on others, or stand beside them

- **`ctx.resting_on(label, basis, *steps)`:** steps worked out from what `basis` established.
  While part of the basis is unknown or unverified they used an assumption in its place, so they
  are shown but decide nothing: the result is unknown or pending, like the basis.
- **`ctx.alongside(label, *steps)`:** steps shown beside a decision they don't affect, such as the
  screening for expedited service.
- **`ctx.until_verified(label, claim)`:** the rule goes on without `claim`, which still has to be
  verified: a bill is not deducted, say. The claim stays in the trace but decides nothing, and
  `facts_left_out(trace)` lists what would have to be verified.
- **`ctx.before_verified(label, claim)`:** the opposite. The law lets the rule go by `claim` for
  now, although something in it isn't verified, such as income for expedited service. It passes, and
  the rule itself has to list what is still open. Anything but a pass or a pending claim is an error.
- **`ctx.apply_verified_only(rule, ...)`:** another rule, going by what is verified only. A step
  that rests on anything else fails. The rule fails when only proof could make it pass, and is
  unknown while an answer nobody has given could. Use it before leaving something out, so that an
  open question is asked instead of being taken for a "no". Its reason codes are not for a notice.
- **`ctx.apply_in_month(month, rule, ...)`:** another rule for another benefit month, the other
  dates kept. Use it for a rule that looks back at earlier months, such as when a transfer
  penalty starts (`ltss.application`). The figures come from the same parameters, so a
  determination still replays.

## Establishing values

Some rules establish a value rather than decide eligibility, such as a household or a family
size. They return `ctx.establish(label, *values)`, built from `ctx.derive(...)`:

- **pass** when every value is known;
- **unknown** when any is missing (the detail names which);
- **pending verification** while any rests on unverified data.

A later rule applies the sub-rule and reads its result with `trace.find("family_size")`. Golden
cases check such values under `expect.values`.
