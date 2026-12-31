# Medically needy children, pregnant people and parents

#227. Code: `api/app/rules/programs/family/`. Cases: `api/golden/family/`. Figures:
`api/params/family/`. Everything is `llm-draft` until a person reviews it.

A child, a pregnant person, or a parent or caretaker relative whose income is over the MAGI limit
can still get Medicaid by spending the difference on medical care (Social Security Act
1902(a)(10)(C); 42 CFR 435.301, 435.831; 210-RICR-40-05-2 section 2.1(A)(2) to (4); State plan
RI-26-0001).

**What it is not yet:** like `abd.medically_needy`, this is a rule with cases. No application asks
for it and no endpoint decides it. Its reason codes have a T-MSIS code (`app/tmsis/situational.py`),
but no words for a notice or a decision page: those come with the application.

## `family.medically_needy`

The budget period (six months from the month of application, or of the renewal), the bills that
count, their order and the day coverage begins are those of
[`abd.medically_needy`](abd.md#community-medically-needy-abdmedically_needy-39), in the shared
`abd/spend_down.py`. The rest differs.

**Groups and limits** (`family.medically_needy.income_standard_fpl_ratio`, of the poverty level on
the day of application). Someone in two groups has the higher limit.

| Group | Limit | Source |
|---|---|---|
| Child under 19 | 266% | 40-05-2 section 2.3(A) |
| Pregnant | 258% | 40-05-2 section 2.1(A)(3) gives it only as the MAGI ceiling (decision of 2026-12-31) |
| Parent or caretaker relative | 138% | 40-05-2 section 2.3(A) |

The State plan's single limit ($1,200 a month for one in 2026, RI-26-0001) differs and is lower.

**Income: two methods, the smaller spend-down** (decision of 2026-12-31). The trace shows both
(`spend_down_ssi`, `spend_down_afdc`) and which was used (`method`).

| | SSI method (`abd.countable_income`) | AFDC method (`family.countable_income`) |
|---|---|---|
| Where it comes from | 40-00-3 section 3.2.8(A)(3)(a)(1): "All MN beneficiaries are subject to the SSI method" | State plan RI-19-0002, Non-MAGI Methodologies A.2 and E.1; 42 CFR 435.831(b)(1) |
| Whose income | The applicant's, part of a spouse's, and part of the parents' for a child under 18 (40-05-1 section 1.11.5) | The applicant's, a spouse's, and the natural or adoptive parents' of a dependent child (State plan C.1); all of it |
| Left out | $20, then $65 and half of earnings; an allowance for the parents and for other children | $90 for each worker, care costs up to $175 or $200, $50 of child support, a dependent child's earnings |
| Family the limit is for | A child alone; an adult with a spouse and the dependent children at home (40-05-1 section 1.11.2) | Wider than whose income counts: stepparents, dependent brothers and sisters, SSI recipients and expected children too (DHS Manual 0334.10.15) |

SSI is usually better for families with wages, AFDC for some who live on benefits. Example: a
mother of one with $8,000 a month in wages has $8,813.40 to spend down for six months by the SSI
method and $32,528.40 by the other; her child has nothing by the first.

Federal law names only the AFDC method or MAGI for these groups. It allows a less restrictive one
when nobody loses by it (42 CFR 435.601(d)), which is what the better of the two does. 435.601(f)
wants such a method in the State plan: that is for the State to confirm.

**No resource test** (decision of 2026-12-31): 40-00-3 section 3.2.8(A)(5) says "Not Applicable".
The State plan's $4,000 and $6,000 differ.

**Refused, never guessed at:** goods or services instead of money; SSI of someone not listed in
`gets_ssi`; a veterans' benefit or other untaxed payment without `based_on_need`; a lump sum without
each of the six months.

Reason codes: `MN-FAMILY-SPENDDOWN-NOT-MET`, `MN-FAMILY-NO-GROUP`.

## Interpretations to confirm

- **Better of two methods.** Each has a State source; no State source combines them.
- **The AFDC details** come from the DHS Manual sections 0326 to 0348, last changed in 2002 and no
  longer in force. Nothing later says how the State applies that method.
- **Under 19.** The State plan's group is under 18, with some under 21. A parent's income stops
  counting at 18 by the SSI method.
- **Expected children** are in the SSI group. 40-05-1 section 1.11.2 doesn't say.
- **Who else is in a parent's group.** A child who is applying (`also_applying`), gets SSI or is
  eligible for MAGI Medicaid (`magi_eligible`) is left out, as section 1.11.2(A)(2) and (4) say.
  With most children on MAGI Medicaid, the group is often the parent alone.
- **The poverty guideline** is the one of the application date for all six months.
- **Not decided here:** a pregnant person found eligible stays so to the end of the postpartum
  period (42 CFR 435.170). A noncitizen's sponsor's income isn't asked for or counted.
- **A student's yearly exclusion** (20 CFR 416.1112(c)(3)) is taken as unused before the period.
