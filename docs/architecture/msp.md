# Medicare Savings Programs

Phase 5, #40. Code: `api/app/rules/programs/msp/`. Cases: `api/golden/msp/`. Figures:
`api/params/msp/`.

Rhode Island calls them the Medicare Premium Payment Program (210-RICR-40-05-1 §1.7). Income
and resources are counted by the SSI method ([abd.md](abd.md)).

| Group | Pays | Medicare | Countable income | Resources |
|---|---|---|---|---|
| QMB | Part A and B premiums, cost sharing | Part A, or Part B for immunosuppressive drugs alone | at or below 125% FPL (100%, plus a disregard of 100%–125%) | $9,950 / $14,910 (2026) |
| SLMB | Part B premium | Part A | above 100%, below 120% | same |
| QI | Part B premium | Part A; not eligible for full Medicaid | at or above 120%, below 168% (135%, plus a disregard of 135%–168%) | same |
| QDWI | Part A premium | lost premium-free Part A on returning to work, and may buy it; not eligible for full Medicaid | at or below 200% | $4,000 / $6,000 |

The disregards are in SPA RI-26-0003 (effective 2026-02-01). The guideline is for one person,
or two when both spouses apply. The resource standard for QMB, SLMB and QI is that of the full
Part D Extra Help.

## Two rules

- **`msp.coverage_group`** (keyed to the benefit month) finds the groups the person qualifies for
  in the month. Its values are `eligible_groups` and `undecided_groups`. January's Social
  Security increase is left out until the end of the month after the year's poverty guideline
  takes effect (1905(p)(2)(D)(i); RICR §1.7.2(B)), and is asked for in those months.
- **`msp.coverage_month`** (keyed to the application date) decides which group covers the month:
  - QMB starts the month after the application.
  - SLMB, QI and QDWI start in the month of application and reach back three months (two for
    applications from 2027-01-01).
  - QI covers months of the application's calendar year only.

  A person who qualifies for more than one group is placed in the first of QMB, SLMB, QI, QDWI.
  Its value is `msp_group`; `MSP-NOT-THIS-MONTH` means a group would fit but none can cover the
  month.

**Judgement calls, favoring the applicant:**

| Question | Used | Instead of |
|---|---|---|
| When QMB begins | the month after the application is filed and the requirements are met (RICR §1.7.2(A)(1)(b)) | the month after the determination (1902(e)(8)) |
| SLMB and QDWI before QMB could begin | in the month of application and up to three months back (42 CFR 435.915(a); RICR silent) | no retroactive coverage |
| A spouse at home who isn't applying, for QMB and SLMB | the applicant's own income ("deeming rules do not apply", RICR §1.7.2(A)(1)(d)) | deeming |
| QDWI with a spouse at home who isn't applying | deeming, as for QI (RICR §1.11.5; §1.7.2 is silent for QDWI) | — |
| A deemed spouse's January Social Security increase | disregarded too, in `title_ii_cola` | the applicant's only (1905(p)(2)(D)(i)) |
| When the guideline "is published" | the month it takes effect (in 2026 both were January) | the date in the Federal Register |

QI's limit is "below" 168%, as the SPA says; the text isn't ambiguous there.

**Deeming for QI and QDWI.** "Deeming applies" to QI (RICR §1.7.2(A)(3)(c)). With a spouse at
home who isn't applying (`spouse_not_applying_at_home`, the spouse named in
`income.ineligible_spouse`), QI and QDWI use the income `abd.countable_income` gives with
deeming, and the guideline for its `family_size`: two when the spouse's income is deemed, one
when it isn't. QMB and SLMB count the applicant's own income against the guideline for one.
Until it is known whether such a spouse is home, QI and QDWI stay undecided.

**Dates in force.** The resource rule starts on 2026-03-19, the date of the regulation text
that was read, and so does `msp.coverage_group`. `msp.coverage_month` starts on 2026-06-19, so
every month it can reach back to is covered.

**Not yet** (#206):

- SSI recipients' QMB
- Part D Extra Help leads and screening
- QI's federal allotment
- the 2027 resource standard and poverty guideline
