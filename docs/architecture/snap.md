# SNAP rules

Rules for SNAP: 7 CFR part 273, and Rhode Island's
[218-RICR-20-00-1](https://rules.sos.ri.gov/regulations/part/218-20-00-1). Code is in
`api/app/rules/programs/snap/`; golden cases are in `api/golden/snap/`. Every parameter and case is
`llm-draft` until a person reviews it, and only [DEMO MODE](demo-mode.md) decides with them. The
[instructions](../review/README.md) and the [checklist](snap-review.md) are for that review.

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
   - They're outside the household unless it asks to include them. Whoever provides the meals can
     ask: the applicant, unless only somebody else in the home shares meals with them.
   - A boarder who pays less than a reasonable amount for board is a member. **Someone in foster
     care is a boarder whatever is paid,** also in the home of relatives, so nobody asks who pays.
   - If nobody has asked the household what it wants, they're outside it here.
     [`snap.eligibility`](snap-determination.md#including-a-foster-child-or-a-boarder) then works
     out whether it has to be asked.
   - They can't take part on their own (`SNAP-HH-BOARDER`).
   - Whether board is "reasonable" (compared with the maximum allotment) is an input until the
     allotment rules exist (#34).
5. **Not eligible at all:** residents of an institution that provides most meals, or of a
   commercial boarding house (`SNAP-HH-RESIDENCE`). Someone who shares the applicant's home on
   paper but lives in an institution is in nobody's household, and their income does not count
   ((b)(7)(vi), RICR §1.2.8(A)).

**Ineligible members** stay in the household for budgeting but not in its size. Each gets a
role in `member_roles`:

| Why ineligible | Role | Income counted for the others |
|---|---|---|
| Program violation, drug felony, fleeing felon, felon not complying with the sentence (273.11(s)), work or workfare sanction | `excluded_full` | All (273.11(c)(1)) |
| No SSN, ABAWD time limit, child support, other-program disqualification | `excluded_prorate` | All but their pro rata share (273.11(c)(2)) |
| Noncitizen | `excluded_prorate` in RI (`snap.ineligible_noncitizen_income`, RICR §1.5.2) | State option (273.11(c)(3)) |
| Student (273.5) | `nonmember` | None, only cash paid to the household (273.11(d)) |

**Outputs**
- `snap_household_members`: everyone counted for budgeting.
- `snap_household_size`: the eligible members only.
- `member_roles`.
- `household_notes`.

With several `excluded_prorate` members, each one's income is divided among everyone and the
shares of all of them are left out. An RI Works grant paid to such a member is divided only if they
also have income of their own (RICR §1.5.6(A)(1)(a)(2)(BB)).

While an elderly or disabled member is `excluded_full`, the others keep the deductions that member
brings: medical costs, uncapped shelter costs, and the utility allowance through energy assistance
(273.11(c)(1)(i), RICR §1.5.6(A)(1)(b)(1)(AA)). The income and resource limits go by the members who
take part.

If nobody can take part, the outcome is `SNAP-HH-NO-ELIGIBLE-MEMBER`. When something is
missing, such as a child's age, whether board is reasonable, or the others' income, the result
is `unknown` and the missing facts are reported as open ([rules.md](rules.md)).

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
  `tanf_service` (the TANF-funded service, Rhode Island's broad-based categorical eligibility,
  which every household has: C19).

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
  disabled member received energy assistance, at this or an earlier address (273.9(d)(6)(iii)(D)(3);
  RICR §1.5.7(C)(1)(a) says the current address, #152);
- otherwise, actual utilities plus the $28 telephone allowance.

A homeless household that pays for shelter or utilities has the $205.66 homeless shelter
deduction subtracted from its income after the other deductions (7 U.S.C. 2014(e)(6)(D), 273.9(d)(6)(i)),
unless the excess shelter deduction from its actual costs is larger. RICR §1.5.7(A)(6)(e)(1)(AA)
calls the amount an estimate of shelter costs, which brings less (#152).

**Rounding:** each income amount, and each step, is rounded to whole dollars, half up
(273.10(e)(1)(ii)(A), RICR §1.15(C)(1)). Shelter and medical costs keep their cents until
totaled (§1.15(C)(2)(a)): the election in 273.10(e)(1)(ii) to keep each cost's cents and round
only the final shelter and medical deductions (C2 in snap-review.md, #103).

**Tests** (`snap.income_and_resource_tests`, RICR §1.15(E)):

| Household | Gross test | Resource test | Net test (100%) |
|---|---|---|---|
| Everyone receives RI Works, SSI or GPA | none | none | none |
| TANF-funded service, gross at or below 185% (200% with an elderly or disabled member) | none | none | none (273.9(a), 273.2(j)(2)(xi); RICR §1.15(A)(6)(a) has it for three or more, #152) |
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

**Shelter costs exclude internet** (P.L. 119-21 §10104), and energy assistance confers the
utility allowance only with an elderly or disabled member (§10103).

## Citizenship, immigration status and students (#33)

These rules (`app/rules/programs/snap/person.py`) decide one person each. A person who fails is
recorded on `snap.household` as `ineligibility: noncitizen` or `student`, and is budgeted as
that table above says.

### `snap.immigration_status`

The rule follows 7 U.S.C. 2015(f) as rewritten by P.L. 119-21 §10108 (from 2025-07-04) and
RICR §1.4.2.
- **Eligible outright:** citizens, nationals, Cuban and Haitian entrants, and COFA residents.
- **Lawful permanent residents** qualify through one of:
  - a status held before adjusting (refugee, asylee, withholding, Amerasian, Iraqi or Afghan
    SIV, Afghan or Ukrainian parolee, trafficking victim, Cuban/Haitian entrant, COFA);
  - membership of an exempt group (American Indian born abroad, Hmong or Highland Lao);
  - five years in a qualified status, counted to the benefit month (1612(a)(2)(L));
  - 40 quarters of work (B);
  - disability benefits (F);
  - a military connection (C);
  - being under 18 (J);
  - being 65 or older and lawfully residing here on August 22, 1996 (I).
- **Ineligible:** every other status (refugees and others not yet permanent residents,
  parolees, other lawful and undocumented people).
- **Reasons:** `SNAP-STATUS-INELIGIBLE`, `SNAP-LPR-NO-CONDITION`.
- **Parameters:** `snap.noncitizen.status_treatment`, `lpr_without_conditions`,
  `lpr_thresholds`, `qualified_months`.
- **Verification:** a noncitizen status has to be verified only when it could qualify the person,
  and citizenship only when it is questionable (RICR §1.6.7(E)(1)). Any status that another source
  contradicts has to be settled first (273.2(f)(4)(iv)). Once proof was submitted, waiting for the
  answer does not hold up the decision (273.2(f)(1)(ii)(B)). What a permanent resident answers about
  the conditions has to be verified too, unless the status record is enough without it.

### `snap.student`

The rule follows 7 CFR 273.5 and RICR §1.4.13. Anyone enrolled at least half time in higher
education must meet one of these exemptions:
- under 18, or 50 or older;
- unfit to work, which receiving disability benefits shows;
- receiving RI Works;
- 20 paid hours of work a week (and, if self-employed, earnings of at least 20 × the $7.25
  federal minimum wage);
- work study;
- on-the-job training;
- an employment and training placement;
- caring for a dependent under 6, or for one aged 6 to 11 without adequate child care (asked
  only then);
- a full-time student who is the single parent of a child under 12.

**Reason:** `SNAP-STUDENT-INELIGIBLE`. **Parameters:** `snap.student.limits`,
`snap.federal_minimum_wage`.

**Questions settled (#105):**
- **American Indians born abroad** take part only as permanent residents: P.L. 119-21 §10108
  limits 7 U.S.C. 2015(f) to citizens and nationals, permanent residents, Cuban and Haitian
  entrants and COFA residents, and RICR §1.4.2(D)(2)(a) says "after adjusting their status to
  LPR". Someone born in Canada to whom INA 289 applies "shall be regarded as having been lawfully
  admitted for permanent residence" (8 CFR 289.2), so is recorded as one. As permanent residents
  they wait no five years (8 U.S.C. 1612(a)(2)(G)). Only that status alone stays unknown.
- **COFA residents** have no condition left: 2015(f)(2)(D) names them, 8 U.S.C. 1612(a)(2)(N)
  lifts the bar for SNAP (a "specified Federal program", (a)(3)(B)), and 1613(b)(3) the
  five-year wait.
- **Working students:** 20 hours a week of paid work is enough (7 U.S.C. 2015(e)(4); 273.5(b)(5)).
  The earnings test is for the self-employed only. RICR §1.4.13(A)(3) applies it to everyone,
  which would add a condition to a federal test; the federal test is followed.

**Still open:** whether someone whose five years end mid-month takes part that month (C20 in
snap-review.md).

## Allotment (#34)

`snap.allotment` (`app/rules/programs/snap/benefit.py`) builds on
`snap.income_and_resource_tests`. It runs after a pass or a provisional pass.

**Monthly allotment** = maximum allotment for the size − 30% of net income.
- The 30% is rounded *up* to the dollar (RICR §1.15.1(D)(3)).
- FY2027 maximums are $306 for one person, $808 for three and $1,023 for four. Sizes 9–17
  add $225 each, and households of 18 or more are capped at $3,887 (FNS FY2027 Table 1).
- Households of one or two get at least the minimum benefit USDA publishes
  (`snap.allotment.minimum`): $24 in FY2026 and $25 in FY2027. RICR §1.5.1 and §1.15(A)(6)
  say $25; §1.15.1(D)(4)(c) still says $24.
- A household of three or more entitled to nothing is denied with `SNAP-NO-BENEFIT`. Only a
  wholly categorically eligible household can reach that: with the net test, $808 − 30% of
  $2,277 is still positive.

**Initial month** (`initial_month: true`, the month of application; RICR §1.15.1(A), (C)):
- **Proration:** the allotment is prorated as allotment × (31 − day) ÷ 30, with the 31st
  counting as the 30th, and rounded down.
- **No minimum benefit** in this month (273.10(e)(2)(ii)(C)), and nothing is issued under
  $10.
- **Combined issuance:** after the 15th, the initial month is issued with the first full
  month (`issued_with_next_month`).
- **Applied in an earlier month:** a household that applied earlier and becomes eligible from
  a later month gets that month in full.

**Outputs:**
- `maximum_allotment`
- `expected_contribution`
- `minimum_benefit`
- `monthly_allotment`
- `initial_month_allotment`
- `issued_with_next_month`

The worked examples of the research (§3.6) are golden cases. Recomputed under these rules,
Example A's phone-only variant gives a $387 excess shelter deduction and $696 net. The research
had $386.50 and $696.50, but the allotment is the same $599.

## Work registration and the ABAWD time limit (#35)

These rules are in `app/rules/programs/snap/work.py` and decide one person each.

### `snap.work_registration`

The rule follows 7 U.S.C. 2015(d), 7 CFR 273.7(b)(1) and RICR §1.11.1. Everyone registers for
work (`work_registrant: true`) unless exempt:
- under 16, or 60 or older;
- 16 or 17 and not the head of household;
- unfit to work, which receiving disability benefits shows;
- an SSI and SNAP joint applicant;
- one of the 2015(d)(2) exemptions, grouped as **"Exempt under 7 U.S.C. 2015(d)(2)"**:
  - complying with RI Works or unemployment-compensation work rules;
  - caring for a child under 6 or an incapacitated person;
  - a student or trainee at least half time;
  - in drug or alcohol treatment;
  - working 30 hours a week, or earning $7.25 × 30.

What happens when a registrant doesn't comply is `snap.work_sanction`, below.

### `snap.abawd_time_limit`

The rule follows 7 U.S.C. 2015(o) as amended by P.L. 119-21 §10102, and RICR §1.11.9.

**The limit:** a person 18 through 64 may get SNAP for three countable months in Rhode Island's
fixed 36-month clock. The clock runs from 2026-09-01 to 2029-08-31 (RI DHS notice of
7/29/2026, `snap.abawd.clock_start`).

**Exceptions:**
- under 18 or 65 or older;
- unfit to work, which receiving disability benefits shows (273.24(c)(2)(i));
- a household member under 14;
- pregnant;
- Indian, Urban Indian or California Indian;
- living in a waived area;
- exempt under 2015(d)(2).

People aged 60–64 and SSI joint applicants are exempt from *registration* but **subject to the
limit**: the statute excepts only the (d)(2) exemptions, and the age limit is in (d)(1).

**Other ways to stay eligible:**
- **The work requirement:** 20 hours a week of work, work program or a combination
  (273.24(a)(1)(iii)), or workfare. Unpaid work and work for goods or services count
  (273.24(a)(2), RICR §1.11.9(D)).
- **Regaining eligibility:** 80 hours in 30 days, with no limit on how often (273.24(d)(3)).
- **The extension:** up to three more months in a row, once, after losing the work that regained
  eligibility.

**Verification:** the hours that meet the requirement, the 80 hours that regain eligibility, and
being unfit to work (273.2(f)(1)(xiv)(A), 273.24(c)(2)). Only the hours that are needed: verified
ones are used first.

**Counting:**
- Countable months are counted from the clock's start up to the benefit month, including
  months counted in other states.
- When nobody has said which months were used, at most the months since the clock started can have
  been. So nothing is asked before the fourth month of a clock.
- A month counts (`countable_month`) when the person is subject, falls short of the
  requirement and gets a full month's benefits.
- **Reason:** `SNAP-ABAWD-TIME-LIMIT`. A person who fails is recorded on `snap.household` as
  `abawd_time_limit`, and their income counts less their share.

**Where RICR's wording differs, federal law is followed (#109):**
- **Ages 60–64 are subject.** 7 U.S.C. 2015(o)(3)(D), as P.L. 119-21 §10102 rewrote it, excepts
  only those exempt under 2015(d)(2); the age limit of work registration is in (d)(1). RICR
  §1.11.9(F)(1)(h) refers to §1.11.1 as a whole (C7 in snap-review.md).
- **Eligibility can be regained any number of times.** 2015(o)(5)(A) and 273.24(d)(3) set no
  limit; only the three more months after losing a job are once in 36 months (2015(o)(5)(C)(ii);
  273.24(e)). RICR §1.11.9(G)(1) says "one (1) time".
- **Hours combine.** 273.24(a)(1)(iii): any combination of work and a work program totalling 20
  hours a week. RICR §1.11.9(B)(1) lists them separately, without forbidding a combination.
- **Where RICR favors the household and the law leaves room,** RICR is followed: 65 is excepted
  (C5) and any child under 14 in the household excepts an adult (C6).

### `snap.work_sanction` (#108)

The rule follows 7 CFR 273.7(f), (j) and RICR §§1.11.5, 1.11.7, 1.11.8. It decides one person,
for either of two provisions that share the same disqualification schedule:
- **Noncompliance:** refusing or failing without good cause to comply with a work requirement
  (273.7(f); RICR §1.11.5).
- **Voluntary quit or reduced hours:** voluntarily quitting a job of 30 hours a week or more, or
  cutting hours below that, without good cause, within 60 days before the application or any
  time after (273.7(j); RICR §1.11.8(A), a flat 60 days rather than the CFR's 30–60 day range the
  state may choose).

**The schedule** (`snap.work.sanction_periods`, RICR §1.11.5(B), applied to voluntary quit by
§1.11.8(A)): disqualified from the month of the violation through the later of
- the 1st occurrence: 1 month;
- the 2nd: 3 months;
- the 3rd or later: 6 months;

or the month compliance is shown, whichever is later (RICR §1.11.7). Someone exempt from the
work requirement when it happened is not sanctioned, and neither is good cause (RICR
§§1.11.5(C), 1.11.8(C)).

**Reason:** `SNAP-DISQ-WORK`, the same code a `work_requirement` match on the disqualification
records gives (`snap.member`); either source bars the person. Like any disqualification, it
counts only once verified (273.2(f)(11)(ii)); until then it bars nobody.

**Only the person (#219).** Disqualifying the rest of the household when its head is sanctioned
is a State option ("at its option", 7 CFR 273.7(f)(5)(i), (j)(3)(viii)). Rhode Island's rule doesn't
take it: RICR §1.2.5 and §1.5.6(A) leave out the sanctioned person only, as for a program
violation, and no section elects 273.7(f)(5). Without an election the default stands, so this rule
decides the sanctioned person only. What RICR does take from the head's sanction is the loss of
categorical eligibility (§1.4(G)(1)(b)), which `snap.eligibility` applies. The reviewer can confirm
that Rhode Island isn't listed for the option in the FNS SNAP State Options Report
(*Could not be retrieved* in [snap-review.md](snap-review.md)).

## Certification periods, reporting and expedited service (#36)

These rules are in `app/rules/programs/snap/certification.py`, keyed to the application date.

### `snap.certification`

| Household | Type | Months | Reporting | Interim report |
|---|---|---|---|---|
| No earned income; every adult (18+) eligible member is 60+ or disabled | `esap` | 36 | change (10 days) | none |
| A migrant or seasonal farmworker | `migrant` | 24 | change | none |
| Everyone else | `simplified` | 12 | income over 130% FPL for the size (`report_income_over`) | 6th month |

- The period starts with the application month (RICR §1.8(B)). ESAP takes precedence.
- Ineligible members are not counted for ESAP.
- **ESAP wording:** RICR §1.24.2 (the ESAP section) says "all adult members", while §1.8(A)(1)
  says "entirely of elderly or disabled members". The rule follows §1.24.2: a grandparent
  raising a grandchild qualifies.
- **Reporting hours:** 7 CFR 273.12(a)(5)(iii)(G)(2) and (a)(1)(vii) also require anyone subject to
  the ABAWD limit to report when their hours fall below 20 a week, whatever the reporting system.
  RICR §1.13.1 does not repeat this, but cannot take away a federal duty: the approval notice
  names each such member (snap-notice.md, #133).

### `snap.expedited_service`

The rule follows 7 CFR 273.2(i) and RICR §1.3.9. A household is entitled to expedited service
if any of these applies:
- monthly gross income under $150, and liquid resources of $100 or less. What a member on SSI
  or RI Works owns is left out (RICR §1.5.5(D)(1)(a)(1), §1.3.9(A)(1), (D)(4); #152);
- a destitute migrant or seasonal farmworker household, with $100 or less;
- gross income plus liquid resources less than shelter costs. These are rent or mortgage plus
  the utility allowance when the household is entitled to it, or else actual utilities and the
  telephone allowance. For a homeless household that pays for shelter they are at least the
  $205.66 (RICR §1.5.7(A)(6)(e)(1)(AA) calls it an estimate of shelter costs, #152).

**Outputs:** `expedited`, and `benefits_due_by` (application date + 7 days). The screening
decides the processing track, not eligibility. An undecided screening leaves both values
missing. `snap.eligibility` uses it to approve a household
[before everything is verified](snap-determination.md#expedited-service-before-everything-is-verified).

## Reported facts and the decision (#113)

The rules above take worked-out figures: a monthly income, a shelter cost, whether someone is
disabled. These rules work them out from facts as evidence recorded them, and put the whole
decision together. [snap-determination.md](snap-determination.md) describes the result, the facts
it can ask for, and the interpretations a reviewer should confirm.

| Rule | What it works out |
|---|---|
| `snap.eligibility` | The decision. This is the rule a determination runs |
| `snap.assessment` | The household, its income and its benefit, on everything reported or only on what is verified |
| `snap.member` | Whether one person can take part |
| `snap.monthly_income` | One income as a monthly amount |
| `snap.monthly_expense`, `snap.expenses` | One bill as a monthly amount, and the totals by kind |
| `snap.countable_resources` | What counts of what the household owns |
| `snap.disability` | Whether a person is disabled as SNAP defines it |

The first three are in `eligibility.py` and the others in `reported.py`.

### `snap.eligibility`, `snap.assessment` and `snap.member`

`snap.eligibility` assesses the household on everything it reported. If something still has to be
verified, it assesses it again without that, and compares the two
([how](snap-determination.md#deciding-without-what-is-not-verified)). An assessment goes like this:

1. **The household and every member's birth date** come first. Nothing else is worked out before
   they are known. If another source contradicts one of these facts, it is settled first, unless it
   makes no difference ([more](snap-determination.md#a-fact-that-another-source-contradicts)).
2. **Each member** can take part unless one of these holds, checked in this order: disqualified,
   immigration status, no Social Security number given or applied for, the time limit, a student
   with no exemption. The first one known decides how their income counts. A disqualification bars
   nobody until it is verified
   ([more](snap-determination.md#a-disqualification-that-is-not-verified)).
3. **What counts** of everyone's income, bills and resources.
4. **The allotment, the certification period and the screening for expedited service.**

- **Age:** someone who turns 60 by the end of the application month already counts as 60 (RICR
  §1.4.11(A)(1)).
- **Categorical eligibility** (273.2(j)(2), RICR §1.5.1): everyone receives SSI or RI Works, or the
  household has the TANF-funded service, which is every household (C19). The service is DHS's
  information publication, and who may have it goes by income alone (RICR §1.5.1(A)(7), (H)(1)(a));
  USDA's chart of November 2026 says "All households are eligible (publication)". Its own gross
  limits of 185% and 200% apply. So the limits of 130%, of net income and of resources apply only to
  a household that can't be categorically eligible (RICR §1.4(G), §1.5.1(G)). Nobody is asked about
  the service, and the forms no longer ask.
  - Noncitizens who can't take part and members disqualified over a work requirement don't have to
    receive anything (RICR §1.5.1(J)(1)), nor does someone who refuses to give a Social Security
    number (FNS Handbook 310 §846; C17, #143). Someone over the time limit does.
  - A household over a limit is asked about a service, or whom its RI Works grant covers, only if
    that would make it eligible.
- **RI Works:** the grant is an income of the person it is paid to. Whom it covers is a separate
  question.
- **Social Security numbers** are deemed given when everyone receives SSI or RI Works (RICR
  §1.5.1(E)(1)(c)). An application for one counts once it is verified (273.6(b)(2)(ii)), and so does
  good cause for not having applied. Good cause lasts through the month after the application
  (`snap.ssn_good_cause_months`, 273.6(d)). After expedited service a number can wait to the end of
  the first full month (`snap.expedited.ssn_months`, 273.2(i)(4)(i)(B), RICR §1.3.9(D)(2)), also in
  the decision on proof of the rest. A baby's can wait six months after the month of birth, or to
  the end of the certification period if that is later (`snap.ssn_newborn_months`, 273.6(b)(4)).
  The notice gives that date on its own (#185).
- **Reasons:** `SNAP-DISQ-IPV`, `SNAP-DISQ-WORK`, `SNAP-DISQ-FLEEING`, `SNAP-DISQ-FELONY`,
  `SNAP-SSN-REFUSED`, `SNAP-NOT-VERIFIED`, and those of the rules above.

### `snap.monthly_income`

- **Conversion** (`snap.income_conversion`): weekly × 4.3333, biweekly × 2.1666, semimonthly × 2
  (RICR §1.6.8(C)(5)), rounded to the dollar (§1.15(C)(1)). An hourly wage is first multiplied by
  the weekly hours.
- **After costs:** income from a business or a rental counts after the costs of earning it.
  Self-employment income for a year is spread over 12 months (§1.5.4(D)(1)).
- **Not counted:** excluded kinds, and the earnings of a child under 18 in elementary or high
  school, or GED classes, however many hours, under a parent's control (273.9(c)(7); §1.5.3(A)(14)
  asks for half time, which brings less, #152).
- **Less often than monthly, or once:** the household is asked for a monthly amount.
- **Verification:** income that counts has to be verified (§1.6.8(C)). So do the hours behind an
  hourly wage, which can be on the record of the job.

### `snap.monthly_expense` and `snap.expenses`

- **Kinds** (`snap.expense_treatment`): shelter, heating or cooling, other utilities, telephone,
  dependent care, child support paid, medical. Internet, alimony and others are not deducted. An
  `other_utility` bill has to be described first.
- **Quarterly to annual bills** are averaged if the household chooses that (273.10(d)(3)).
- **Medical costs** count only for an elderly or disabled member.
- **Electricity** can run heat or air conditioning, which brings the standard utility allowance. A
  household with an electric bill and no heating bill is asked (RICR §1.5.7(C)(2)).
- **An ineligible member's bills:** when an `excluded_prorate` member with income pays shelter,
  utilities, dependent care or child support, the bill is divided like their income
  (273.11(c)(2)(iii)). The utility allowance is never divided (RICR §1.5.6(A)(1)(a)(3)(DD)).
- **Verification:** medical costs, child support paid, heating or cooling bills, and energy
  assistance. Rent and dependent care only when questionable, and in the Elderly Simplified
  Application Project heating or cooling too (RICR §1.24.5(B)(1)).

### `snap.countable_resources`

- **Counted:** cash, accounts, certificates, stocks and bonds (`snap.resource_treatment`).
- **Not counted:** the home, retirement accounts, life insurance, one vehicle for each adult up to
  two, one burial lot for each member, and whatever belongs to a member who receives SSI or RI
  Works (RICR §1.5.5(D)).
- **Another vehicle** doesn't count if selling it would bring $1,500 or less. Otherwise it counts for
  what is left after what is owed on it, or for its value over $4,650 if that is more
  (`snap.vehicle_value`, RICR §1.5.5(H)(6), (M)). The vehicles that would count for most are the
  ones the adults may keep.
- **Jointly owned:** counts in full until a smaller share, or no access, is verified (273.8(d)).
- **Property whose treatment depends on its use** is asked about only if the total could end up on
  either side of the limit. The same goes for whose something is, if another source contradicts it.

### `snap.disability`

Only certain benefits and findings make a person disabled for SNAP: SSI, Social Security
disability, a total veterans' rating and others (7 CFR 271.2, RICR §1.4.11(A)). They have to be
verified. Someone who says they are disabled is asked which they receive. So is someone from 18 to
59 with Social Security, veterans' benefits or a pension, which can be paid for a disability
(`snap.disability_income_from_age`). From 60 on people count as elderly anyway, so it is asked only
if it could let them take part: a disability lifts the time limit, which goes on until 65
(273.24(c)(2)(i)), and it is one of the conditions for permanent residents.
