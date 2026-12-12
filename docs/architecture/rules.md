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
- **`reason_codes()`:** returns the codes of the nodes that agree with the overall outcome, so a
  failed alternative never explains a pass.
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

No program rules exist yet. They arrive with their phases, starting with MAGI (#28).

## Establishing values

Some rules establish a value rather than decide eligibility, such as a household or a family
size. They return `ctx.establish(label, *values)`, built from `ctx.derive(...)`:

- **pass** when every value is known;
- **unknown** when any is missing (the detail names which);
- **pending verification** while any rests on unverified data.

A later rule applies the sub-rule and reads its result with `trace.find("family_size")`. Golden
cases check such values under `expect.values`.
