# The PolicyEngine-US oracle (#26)

A second calculator to check our rules against. PolicyEngine-US is an open-source model of US tax and benefit programs. The oracle sends our golden cases to it and reports where its answer differs from what the case expects. It decides nothing, fails nothing, and never runs in production ([ADR 0006](../adr/0006-rules-engine.md), [research 05 §A4(5)](../research/05-rules-engine-and-compliance.md)).

## The container and the flag

PolicyEngine is AGPL-3.0, so it runs only as its own published image, unmodified and reached over HTTP. [licensing.md](../licensing.md) sets out the boundary.

- **Image:** `ghcr.io/policyengine/policyengine-household-api:us-2.239.23`, pinned by digest (policyengine-us 2.239.23). Its tags `current` and `frontier` move every week, so an upgrade is a deliberate change of the pinned tag and digest in `docker-compose.yml` and `.github/workflows/ci.yml` together.
  - Authentication and analytics are off in the image by default, and it needs no cloud service.
  - We turn its rate limit off (`RATE_LIMIT__ENABLED=false`), since every case is one request.
- **Flag:** `POLICYENGINE_ORACLE` (setting `policyengine_oracle`), off by default.
  - With it off, `python -m app.oracle` asks nothing and says so.
  - In production the settings refuse to load with it on.
  - `POLICYENGINE_URL` says where the container is (default `http://policyengine:8080`).
- **Locally:** `make oracle` starts the `policyengine` service (Compose profile `oracle`, so `make up` never starts it). It runs the comparison with the flag on and writes `build/policyengine-oracle.md`. The service has no port on the host. `docker compose --profile oracle stop policyengine` stops it.
- **In CI:** the job `PolicyEngine oracle (report only)` runs only when the repository variable `POLICYENGINE_ORACLE` is `true`. It puts the report in the run's summary. It has `continue-on-error`, no job needs it, and branch protection doesn't require it.
  - The variable stays unset until #58, the legal opinion, is answered.

## What is compared

`app/oracle/policyengine.py` takes the golden cases of `magi.coverage_group` and translates each into a PolicyEngine household. The applicant's `is_medicaid_eligible`, `medicaid_category`, `medicaid_income_level` and `chip_category` are requested for the year of the benefit month.

- **Translation is faithful or skipped, never guessed.**
  - What is sent: ages, a pregnancy, Medicare, and income that is wages, Social Security or a taxable pension given monthly (×12, since PolicyEngine's Medicaid variables are yearly).
  - Tax units come from who files jointly and who claims whom. A unit with a spouse in it is marked `cohabitating_spouses`, since a spouse living with someone is in their household however they file (42 CFR 435.603(f)(4)); without it PolicyEngine counts only the tax unit. Marital units come from spouses. The family, SPM unit and household are everyone, when everyone lives together. The state is `RI`, which has to be said: PolicyEngine assumes California otherwise.
  - Any other fact skips the case and says which: a caretaker relative, a student, a non-custodial parent's claim, a tax year, another kind of income or frequency, or people in separate homes. A case that expects neither pass nor fail is skipped too.
- **Groups are compared by kind:** children, pregnancy, parents and caretakers, the adult group.
  - PolicyEngine's SSI, senior-or-disabled and medically-needy categories count as "no MAGI group", since the rule compared decides MAGI groups only (42 CFR 435.603(j)). The report still shows its category.
  - PolicyEngine answers CHIP apart from Medicaid. Our groups cover a child or a pregnancy whichever program pays (the split decides funding only), so a CHIP child or pregnancy is that group.
- **The expectation compared is the case's own.** The golden tests already prove our rule gives it.

## The report

The report lists how many cases agree, differ as expected and differ unexplained, and which were skipped and why. Each difference shows both answers, PolicyEngine's category and the income as a share of the poverty guideline.

- **Expected differences** are listed in `app/oracle/known_divergences.yaml`, by case id with the reason and its source. A test keeps every entry pointing at a case that exists.
- **An unexplained difference is a question for a person, never a verdict.** PolicyEngine is a screening model (research 05 §A2.3). Check the law. If our rule is wrong, fix it with a golden case that cites the source. If PolicyEngine differs on purpose or is wrong, add the case to the list with the reason. Never copy a figure from PolicyEngine ([licensing.md](../licensing.md)).
- The command exits 1 only when PolicyEngine can't be reached or refuses a request; its message names no person. Differences exit 0.

## First run (2026-12-26, us-2.239.23)

15 cases compared: 11 agree, 4 differ as expected, none unexplained. 3 were skipped: one expects unknown, one has a caretaker relative, one a non-custodial parent's claim.

The first comparison found 5 unexplained differences. Two came from the translation, and both now agree. Each of the other four was checked against the published law, which supports our answer. They are listed as known, with sources, in `known_divergences.yaml` (`llm-draft` until a person reviews them):

| Case | Ours | PolicyEngine | Why |
|---|---|---|---|
| A parent at 136% FPL | parents and caretakers | adult | 210-RICR-30-00-1 §1.6(B): parents and caretakers to 133% (138%). PolicyEngine's RI parent limit is the §1931 level only (1.21). Both find her eligible |
| In 2019 a parent at 140% FPL | parents and caretakers | no group | §1.6 as in force 06/07/2018 to 12/26/2024: "from 116% to 141% of the FPL"; the same missing group |
| A wife filing separately on her own tax family's income | adult | no group | 42 CFR 435.603(i), which PolicyEngine doesn't apply to Medicaid |
| An adult a cent over 138% FPL | no group | adult | PolicyEngine rounds monthly limits up to the whole dollar, a convention of its own. RI publishes percentages and no rounding rule; 138% for one is $1,835.40 (HHS 2026) |

The two translation gaps:
- **Pregnancy at 255%:** PolicyEngine pays for it with CHIP, not Medicaid.
- **Spouses filing separately:** PolicyEngine ignored the husband unless told the spouses live together.

## Extending it

SNAP (`snap`, `is_snap_eligible`) and the Medicare Savings Programs (`is_qmb_eligible`, `is_slmb_eligible`, `is_qi_eligible`; PolicyEngine has no QDWI) are next. Each needs a translation of its own golden inputs, with the same rule: what has no faithful counterpart is skipped with its reason.
