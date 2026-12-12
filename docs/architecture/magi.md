# MAGI Medicaid rules

Phase 3. Code: `api/app/rules/programs/magi/`. Cases: `api/golden/magi/`. Figures:
`api/params/magi/`.

## Household composition (#28)

`magi.household` builds **one applicant's** household under 42 CFR 435.603(f) and counts its
family size under 435.603(b). Each member of a family is evaluated separately, and their
households can differ.

| Situation | Paragraph | Household |
|---|---|---|
| Expects to file, and nobody expects to claim them | (f)(1) | The taxpayer and everyone they expect to claim |
| Expects to be claimed | (f)(2) | The claiming taxpayer's household, including that taxpayer's spouse at home |
| Claimed, but not as a spouse or child (for example a parent) | (f)(2)(i) → (f)(3) | Non-filer rules |
| A child living with both parents, who won't file jointly | (f)(2)(ii) → (f)(3) | Non-filer rules |
| A child claimed by the non-custodial parent | (f)(2)(iii) → (f)(3) | Non-filer rules |
| Neither files nor is claimed | (f)(3) | The person, plus these if living with them: spouse; children under the age limit; and, for a child, parents and siblings under the age limit |
| Married and living together | (f)(4) | Always in each other's household |
| A claim that can't be established | (f)(5) | Counts only as (f)(3) would |

**Family size.** A pregnant woman counts as herself plus the children she expects. For other
members of her household, the State's election applies.

**Input.** `HouseholdFacts` holds the people, with expected filing and claims for the current
tax year, the relationships (spouse; parent, covering natural, adopted and step; sibling,
including half and step), and who lives together. Siblings are also inferred from a shared
parent.

**When facts are missing,** the rule is `unknown` and `facts_needed` lists what to ask, for
example "age of kid" or "whether adult expects to file taxes".

### Rhode Island's elections

Both are confirmed on the approved State Plan Amendment pages:
[RI SPA 13-0020](https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-13-0020-MM3.pdf),
page S10, effective 1 January 2014.

| Option | RI's election | Parameter |
|---|---|---|
| 435.603(f)(3)(iv) age for children | Age 19. The full-time-student extension to 21 is not elected. | `magi.household.child_age_limit` |
| 435.603(b) pregnant woman in another's household | Herself plus expected children. 210-RICR-30-00-5.4(A)(2)(d) says the same. | `magi.household.pregnant_woman_in_others_household` |

The same page also elects:
- **cash support** from a claiming taxpayer counts for (f)(2)(i) dependents, under 435.603(d)(3);
- **current monthly income** for current beneficiaries.

Both belong to MAGI income (#29).

### An interpretation to confirm

Under (f)(5), when a claim can't be reasonably established, the person claimed is treated as not
claimed for their own household too. The regulation speaks only of the taxpayer's household.
This is recorded in the code and is part of the `llm-draft` review.
