# SNAP rules

Rules for SNAP: 7 CFR part 273, and Rhode Island's
[218-RICR-20-00-1](https://rules.sos.ri.gov/regulations/part/218-20-00-1). Code is in
`api/app/rules/programs/snap/`; golden cases are in `api/golden/snap/`. Every parameter is
`llm-draft` until the State reviews it.

## Household composition (#32)

Rule `snap.household`.

Unlike MAGI, a SNAP household is one unit, shared by everyone in it. It is built from the
people in the applicant's home:

1. **Meals.** People who customarily buy and cook food together are one household (273.1(a)).
2. **Required combinations.** These are joined even if they eat apart (273.1(b)(1)):
   - spouses;
   - a person under 22 and their natural, adoptive or step parent;
   - a child under 18 (not a foster child) and an adult who has parental control of them.
3. **People who may be separate.** Their meal ties don't count, but their required
   combinations do. Spouses and young children go with them.
   - Roomers (b)(5) and live-in attendants (b)(6).
   - Residents of elderly housing, treatment centers, group homes for disabled people,
     battered-women shelters and homeless shelters ((b)(7)(vi)(A)–(E)).
   - **The elderly option (b)(2):** someone 60 or older, unable to prepare meals because of a
     permanent disability, who asks to be separate. This is granted only if the others' gross
     monthly income is at most 165% of poverty for their size
     (`snap.household.elderly_disabled_separate_income_limit`, from FNS's FY2026 and FY2027
     Income Eligibility Standards, Table 3).
4. **Boarders and foster individuals (b)(3), (b)(4).**
   - They're outside the household unless it asks to include them, or they pay less than a
     reasonable amount for board.
   - They can't take part on their own (`SNAP-HH-BOARDER`).
   - Whether board is "reasonable" (compared with the maximum allotment) is an input until the
     allotment rules exist (#34).
5. **Not eligible at all:** residents of an institution that provides most meals, or of a
   commercial boarding house (`SNAP-HH-RESIDENCE`).

**Ineligible members** stay in the household for budgeting but not in its size. Each gets a
role in `member_roles`:

| Why ineligible | Role | Income counted for the others |
|---|---|---|
| Program violation, drug felony, fleeing felon, work or workfare sanction | `excluded_full` | All (273.11(c)(1)) |
| No SSN, ABAWD time limit, child support, other-program disqualification | `excluded_prorate` | All but their pro rata share (273.11(c)(2)) |
| Noncitizen | `excluded_prorate` in RI (`snap.ineligible_noncitizen_income`, RICR §1.5.2) | State option (273.11(c)(3)) |
| Student (273.5) | `nonmember` | None, only cash paid to the household (273.11(d)) |

**Outputs**
- `snap_household_members`: everyone counted for budgeting.
- `snap_household_size`: the eligible members only.
- `member_roles`.
- `household_notes`.

If nobody can take part, the outcome is `SNAP-HH-NO-ELIGIBLE-MEMBER`. When something is
missing, such as a child's age, whether board is reasonable, or the others' income, the result
is `unknown` and `facts_needed` lists it.

**Compared with MAGI:** adult siblings who share food are one SNAP household, but each is their
own MAGI household. A test runs both rules on the same people.

**Dates**
- The ages follow 7 CFR 273.1 as last amended on 2019-06-14.
- The 165% table starts in FY2026.
- The noncitizen option starts with the RICR version effective 10/25/2026. It is read only when
  a household has an ineligible noncitizen.

## Income, deductions and the income and resource tests (#33)

`snap.net_income` (`app/rules/programs/snap/financial.py`) builds on `snap.household`. Inputs:
- each member's monthly income items;
- the household's expenses (`SnapExpenses`);
- which members are disabled;
- countable resources;
- categorical status: `none`; `all_assistance` (everyone receives RI Works, SSI or GPA); or
  `tanf_service` (authorized a TANF-funded service, Rhode Island's broad-based categorical
  eligibility).

**Gross income**
- Each income kind is earned, unearned or excluded (`snap.income_treatment`, 7 CFR 273.9(b), (c)).
- An `excluded_full` member's income counts in full. An `excluded_prorate` member's counts less
  their pro rata share. A student's doesn't count.
- Legally obligated child support paid to non-members is excluded (`snap.child_support_paid`,
  RICR §1.5.3).

**Deductions**, in the order of 273.10(e)(1)(i):

| Deduction | Rule | Parameter |
|---|---|---|
| Earned income | 20% of earned income | `snap.deduction.shares` |
| Standard | by household size; six or more get the six-person amount | `snap.deduction.standard` |
| Medical (elderly or disabled members) | costs over $35: RI's $183 standard, or actual costs over $35 when they exceed $218 | `snap.deduction.amounts` |
| Dependent care | actual | none |
| Excess shelter | shelter costs over 50% of the income left; capped at $769 unless a member is elderly or disabled | `snap.deduction.amounts`, `snap.deduction.shares` |

**Shelter costs** are rent or mortgage plus one of:
- the $874 standard utility allowance, when heating or cooling is billed, or when an elderly or
  disabled member received energy assistance;
- otherwise, actual utilities plus the $28 telephone allowance.

A homeless household that pays for shelter uses the $205.66 estimate, or its actual costs if
they are higher.

**Rounding:** amounts are whole dollars, half up (273.10(e)(1)(ii)(A)). Rhode Island's election
is open in #103.

**Tests** (`snap.income_and_resource_tests`, RICR §1.15(E)):

| Household | Gross test | Resource test | Net test (100%) |
|---|---|---|---|
| Everyone receives RI Works, SSI or GPA | none | none | none |
| TANF-funded service, gross at or below 185% (200% with an elderly or disabled member) | none | none | yes |
| Otherwise, with an elderly or disabled member | none | $4,750 | yes |
| Otherwise | 130% | $3,000 | yes |

- Limits are inclusive.
- When a household with a TANF-funded service is over its ceiling, the failed ceiling test stays
  in the trace and the normal tests apply.
- Reasons: `SNAP-GROSS-OVER`, `SNAP-NET-OVER`, `SNAP-RESOURCES-OVER`.

**Dates**
- The 100% and 130% limits are FNS's FY2026 and FY2027 Income Eligibility Standards (the
  FY2027 figures match RICR Tables I and II).
- The 185% and 200% ceilings, deductions, allowances and resource limits are RICR's figures
  effective 10/1/2026; the rules start with the RICR version effective 10/25/2026.
- The FY2027 standard utility allowance is still sourced only from RICR (#56).

**Not yet covered:**
- Noncitizen eligibility (273.4) and student eligibility (273.5) are inputs to the household
  rule (`ineligibility`), not decided here.
- The benefit amount, the minimum benefit and the denial of 3+ person households with no
  benefit are #34.
