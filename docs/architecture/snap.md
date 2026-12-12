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
