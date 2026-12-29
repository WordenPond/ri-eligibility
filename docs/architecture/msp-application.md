# Applying for a Medicare Savings Program, and deciding it

Issue #231. Code: `api/app/schemas/msp_application.py`, `api/app/services/msp_applications.py`,
`api/app/routes/msp_applications.py` and the rule `msp.application`
(`api/app/rules/programs/msp/application.py`). What it shares with the EAD application
([ead-application.md](ead-application.md)) is `SsiApplicationIn`, `SsiApplicationService`
(`api/app/services/ssi_applications.py`) and `api/app/rules/programs/abd/reported.py`. Tests: `api/tests/test_msp_applications.py` and
`api/golden/msp/application.yaml`. The rules are described in [msp.md](msp.md).

A worker records an application. Its facts become self-attested evidence, written in one
transaction as for SNAP ([snap-application.md](snap-application.md)). Then the worker asks for a
decision on a month. Each request records new determinations and never changes one.

**A pass grants eligibility, not yet enrollment.**
- A decision that passes grants an eligibility segment ([below](#eligibility)); nothing is sent
  to CMS or the State's buy-in files yet (#52).
- A decision that passed or failed has a notice ([medicaid-notice.md](medicaid-notice.md)); one
  that would end coverage already granted doesn't yet (#44).
- Whoever applies also has to have an eligible citizenship or immigration status
  ([below](#citizenship-and-immigration-status)).
- Whether someone could get full Medicaid instead, which QI and QDWI need, is left unknown until
  the ABD rule decides it (#231).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/msp/applications` | `person:write` | `201`, the application id and a person id for each `ref`. A retry with the same `submission_key` returns the one recorded, with `200`; the same key with other answers is `409 submission_changed` |
| `GET /v1/msp/applications` | `person:read` | A page of applications, newest first: `page`, `page_size` (up to 100), `filed_from`, `filed_to`, `decided`. Each row has only the applicant's legal name, the dates, the status and `decided`: every person applying has a latest decision that passed or failed (#48) |
| `GET /v1/msp/applications/{id}` | `person:read` | The dates, the `applicant` and the `people` in the order listed: person id, ref, legal name and whether they apply. `404` if unknown |
| `GET /v1/msp/applications/{id}/determinations` | `determination:read` | The decisions on it, newest first: `determination_id`, `person_id`, `month`, `created_at`, `outcome`, `demo`. `404` if unknown |
| `POST /v1/msp/applications/{id}/determine` | `determination:create` | `201`, `{"determinations": [...], "granted": [...]}`: one determination for each person applying, the applicant first, each shaped like `GET /v1/determinations/{id}`, and the eligibility they granted ([below](#eligibility)) |
| `GET /v1/msp/applications/{id}/answers` | `evidence:record` | What a decision reads about each person's Medicare, and whether the application has its income and resources ([below](#answers-after-filing)) |
| `POST /v1/msp/applications/{id}/people/{person_id}/medicare` | `evidence:record` | Records one person's Medicare answers, then returns the answers as `GET .../answers` does |
| `POST /v1/msp/applications/{id}/figures` | `evidence:record` | Records the income and resources of an application filed without them, then returns the answers |
| `POST /v1/msp/applications/{id}/income-proof` | `evidence:record` | `204`: documents prove `{"person_id"}`'s income ([below](#proof-of-income-and-resources)). `404` if the person isn't on the application; `409 nothing_to_prove` if none of it waits for proof |
| `POST /v1/msp/applications/{id}/resource-proof` | `evidence:record` | `204`: documents prove the value of the resources `{"person_id"}` owns, alone or with someone. `404` and `409 nothing_to_prove` as for income |
| `POST /v1/msp/applications/{id}/asset-check` | `evidence:record` | `200`, `{"asked", "without_ssn"}`: the asset verification system is asked about everyone on the application who gave a Social Security number ([below](#electronic-asset-checks)). Counts only, never what was found. `409 refused` if it wouldn't be asked, and nothing is recorded. An optional `{"month"}` says which month it is for, as for `determine`: for the one that renews a period, it begins the renewal ([renewal.md](renewal.md#when-a-renewal-is-initiated)) |
| `POST /v1/msp/applications/{id}/income-check` | `evidence:record` | `200`, `{"asked", "without_ssn"}`: state wage data and SSA are asked about everyone on the application who gave a Social Security number ([below](#electronic-income-checks)). Counts only. `409 refused` if a source wouldn't be asked, and nothing is recorded. An optional `{"month"}` says which month it is for, as for `determine`: for the one that renews a period, it begins the renewal ([renewal.md](renewal.md#when-a-renewal-is-initiated)) |

The three reads are shared with the other applications decided by the SSI method
(`SsiApplicationService.list_applications`, `as_recorded`, `list_determinations`) for the
worker's screens (#48). Each read is recorded in the audit log, one event per table with the
columns it showed and never a value.

`determine` takes an optional body, `{"month": "2026-12-01"}`: the first day of the month to
decide. Without it, the month of application. QMB starts the month after the application, so a
worker usually asks for that month too. It answers 409, and records nothing, with:
- `parameters_not_reviewed`: unless in [DEMO MODE](demo-mode.md)
- `rules_not_in_force`: applications before 2026-06-19
- `person_merged`
- `already_being_decided`: another request is deciding the same application; try again

## The worker's screens

Issue #48. Code: `frontend/src/pages/SsiApplicationPage.tsx` with `frontend/src/ssi/draft.ts`,
`SsiApplicationsPage.tsx`, `SsiDecidePage.tsx`, `frontend/src/determination/SsiResult.tsx` and
`frontend/src/lib/ssiApplications.ts`. The same pages serve Medicaid for elders and adults with
disabilities, under `/ead` ([ead-application.md](ead-application.md#the-workers-screens)), and
long-term services and supports, under `/ltss`
([ltss-application.md](ltss-application.md#the-workers-screens)): each
takes the program as its `kind`, and `PROGRAMS` says where each one's API and pages are and which
rule decides it.

| Path | Permission | What it does |
|---|---|---|
| `/msp/apply` | `person:write` | Enter an application on one page: the date, the applicant and their Medicare, a spouse who lives with them (applying or not), income, resources owned alone or together, and Extra Help. The Medicare questions and the objection may be left open, and the decision asks for them then. Income the contract refuses (rent received, lump sums, foster care payments, pay by the day or once) isn't offered. A retry sends the same `submission_key`. The answers are held in the page's memory only, and erased once it is left |
| `/msp/applications` | `person:read` | Open an application by its number, or find it in a list filtered by date filed and whether it is decided |
| `/msp/applications/{id}` | `determination:create` | Who is on it and who applies; the decisions already made, by person and month; decide the month of application or another, from a year before it to a year past the later of it and today. What a request decided, and the eligibility it granted, is shown at once. With `evidence:record` too, the [answers after filing](#answers-after-filing) (`frontend/src/ssi/MspAnswers.tsx`), and checks and proof (`frontend/src/case/ChecksPanel.tsx`): ask about income or bank accounts for a month, and record that documents prove someone's income or resources |
| `/determinations/{id}` | `determination:read` | An MSP decision is shown in its own view: the person decided, the group, until when, the groups the person qualifies for and those not decided yet, the reasons in words, what is missing, the notice once it passed or failed, and how it was decided |

The notice page is the same as for SNAP ([medicaid-notice.md](medicaid-notice.md)). A decision
made in [DEMO MODE](demo-mode.md) is labeled in the list, in what was just decided and in its
view. Every word is in `frontend/src/i18n/locales/{en,es}.json`: what both programs say under `ssi`,
what names the program under `msp`, and reason codes under `explain.reasons`; `ssiWords.test.ts`
checks every reason code and group, and `keysUsed.test.ts` that every fixed key the code asks for
exists. The steps, values, choices and figures of the rules have words under `explain` too, checked
the way SNAP's are (#254, `docs/architecture/snap-result-view.md`, "Words"): `ssiWords.test.ts`
reads the tokens harvested into `ssiRuleTokens.json`. Only the notes in which the SSI method explains
how it counted income and resources (`income_explained`, `resources_explained`) stay in English, as
the rules write them with people and amounts in them, and the page marks them `lang="en"`. Each field of the form has the id of
its place in the request (`people-0-medicare-part_a`), so an error the API returns is shown at
that field.

## What the application holds

- **People:** the applicant, and their spouse if they live together (`spouse`), applying or not.
  Nobody else. `spouse: null` says there is no such spouse.
- **Medicare, for each person:**
  - `part_a`: `premium_free`, `bought` or `none`
  - `part_b`
  - `part_b_immunosuppressive_only`
  - `may_buy_part_a_after_work` (only without Part A)

  Parts held become `medicare_entitlement` rows. The rest goes in the registered fact
  `msp_answers` ([fact-types.md](fact-types.md)), with `applying`: no Medicare record can say
  that someone has no Part A.
- **Income:** gross, an amount and how often, with `hours_per_week` for hourly pay and
  `business_expenses` for self-employment. **Refused for now**, rather than guessed at:
  - pay by the day and one-time payments
  - lump sums
  - rent received, whose expenses aren't on record
  - foster care payments
- **Resources:** the value after debts, owned by one person or by both spouses (half each).
- **Extra Help:** `extra_help_filed_on` and `objected_to_msp_application`, about the applicant
  (Social Security Act 1935(a)(4)). An application SSA sends as an Extra Help lead is recorded
  with the same facts, SSA as their source ([lis-leads.md](lis-leads.md)).

Any answer that is left out stays open, and the decision asks for it.

## Answers after filing

Code: `app/services/msp_answers.py`, the last three endpoints [above](#endpoints), and
`frontend/src/ssi/MspAnswers.tsx` on the decision page. Recording an answer decides nothing: the
worker decides again. Only staff who record evidence may (`evidence:record`, never assisters,
as for SNAP's [answers](snap-answers.md)).

- **Medicare, for one person on the application:** any of `part_a` (`premium_free`, `bought`,
  `none`), `part_b`, `part_b_immunosuppressive_only` and `may_buy_part_a_after_work`, with
  `proof`: `self_attested` (the person said so; unverified), `document` (verified) or `cms_data`
  (CMS's Medicare data; verified). Only the answers given change.
  - A part held is a `medicare_entitlement` row. One the person only said they had is
    corrected with the proof, and what they said stays in its history; `premium_free` or
    `bought` can be corrected the same way. **What was proved is never lost:** the same answer
    without better proof changes nothing, and a different one that isn't verified, against a
    verified record, is `409 on_record`.
  - `none`, the immunosuppressive drugs and buying Part A after work go in `msp_answers`, as a
    correction of that fact, so the earlier answers stay in its history. The fact holds all of
    a person's answers, so its latest version carries the source of the latest answer, and the
    versions before keep theirs (an Extra Help date from SSA, say). A decision reads its values,
    not its source. Part A recorded later
    replaces a `none`, and buying it no longer applies.
  - **Refused, never written over:** `none` for Part A, or `false` for Part B, when a Medicare
    record says otherwise (`409 on_record`); a record changes only through a change. Part B only
    for drugs without Part B, or buying Part A while having it (`409 answers_conflict`, or `422`
    when the request says both). A request with no answer is `422 nothing_answered`.
  - Someone not on the application, or an unknown application, is `404`.
- **Income and resources, once:** only for an application recorded without them, which is an
  [Extra Help lead](lis-leads.md) that came without figures (`figures_not_reported`). The rows
  are those of the form, naming people by the application's refs (`applicant`, `spouse`), with
  `proof`: `self_attested` or `document`. Both lists may be empty: no income and no resources is
  an answer. They are recorded together, and `figures_not_reported` is taken off the answers. An
  application that has its figures already is `409 figures_on_record`: a later change of
  income or resources is a change, not an answer. A ref not on the application is
  `409 unknown_ref`; income the contract refuses, or one resource owned twice by the same
  person, is `422`.

Each fact is valid from the application date, reported on the day it is recorded, with
`answered after filing` as the reason. Every read is recorded in the audit log, one event per
table with its columns; the log has only `msp_answers_recorded` or `msp_figures_recorded` with
the application id.

## Proof of income and resources

Code: `app/services/application_proof.py` (#43), shared with EAD, LTSS and MAGI. Income and
resources from the form are what the person said, so a decision on them is pending until they are
proved. When electronic data can't prove them, the agency asks for documents (42 CFR
435.952(c)(2); 435.952 covers assets too, and stays in force under P.L. 119-21, CIB 11/18/2025
App. F). A worker who has them records it (`evidence:record`, never assisters):

- `income-proof`: each income of the person on the application date not verified yet (pay stubs,
  an award letter) is corrected to the same amounts, `verified` by `document`.
- `resource-proof`: the value of each resource the person owns on the application date, alone or
  with someone, not verified yet (a bank statement, a deed). A resource owned together is proved
  once, by either owner.

What was said stays in each record's history. Recording decides nothing: the worker decides
again. The log has only `income_proved` or `resources_proved` with the application id. Before
asking for documents, the worker can ask electronic sources: for income
([below](#electronic-income-checks)), and for resources, an asset verification system
([below](#electronic-asset-checks)).

## Electronic asset checks

Code: `app/services/asset_data.py`, `app/services/ssi_assets.py`,
`app/rules/programs/abd/verification.py` (#43). Each State verifies the resources of aged, blind
and disabled applicants with an asset verification system (AVS) that asks financial institutions
(Social Security Act §1940; 42 CFR 435.948(a)), and compares what it finds with what the
application reports (§435.952(c), which covers assets and stays in force under P.L. 119-21, CIB
11/18/2025 App. F).

- **The number.** Each person on the form may give `ssn`, as on the MAGI form: refused as
  `ssn_invalid` without echoing it, kept encrypted as an identifier, never on two records.
- **Asking.** `asset-check` asks about everyone on the application (applying, or the spouse whose
  resources count) with a number on the application date. Each answer is the registered fact
  `asset_data` (`balances`: each account's balance by the source's own reference, never an
  account number; `asked_on`, the day in Rhode Island), from `avs`, verified, valid from the
  application date, beside the resources reported, never in place of them. Asked again, the
  latest answer counts. The only client is `SyntheticAssetData`: synthetic numbers only, never in
  production (`409 refused`). Never add a client for a real AVS without a decision to; a real one
  needs the person's written authorization (§1940(b)), a name and an address too.
- **Deciding.** `determine` gives `msp.application`, `abd.ead_application` and `ltss.application`
  what was found as `asset_data`: the people asked, and each account once, with the people it
  names as owners (an account found for both spouses is one account they own together). When
  the AVS was asked about everyone whose resources count, and the decision waits for deposit
  accounts reported and not proved, the application is decided again with the accounts found in
  place of the deposit accounts reported. `abd.resource_compatibility` passes when the two
  decisions agree: then the deposit accounts reported are taken as `reasonably_compatible` and
  the application is decided a third time on them, which is the decision shown. When they
  disagree, the first decision stands, pending, with the comparison beside it, and the worker
  asks for documents (`resource-proof`). A decision that fails, or can't be made, on what was
  reported compares nothing. For MSP the same decision means the same program too (QMB, SLMB,
  QI or QDWI): each has its own standard.
- **What isn't compared.** The AVS says nothing about a house, a car or anything else not held by
  a financial institution: those still wait for documents. Accounts found that weren't reported
  at all change nothing here; how they are reported, as a change, is for the State to decide.

## Electronic income checks

Code: `app/services/benefit_data.py`, `app/services/income_data.py` (shared with MAGI),
`app/services/ssi_income.py`, `check_income` in `app/rules/programs/abd/verification.py` (#43).
The State asks its data sources about income before asking for proof (42 CFR 435.948(a),
435.949, 435.952(c)): the State's wage records or The Work Number for wages, and the Social
Security Administration for Social Security and SSI.

- **Asking.** `income-check` asks both about everyone on the application with a Social Security
  number on the application date. Each answer is recorded beside the income reported, never in
  place of it: `income_data` (the wages a month, as for MAGI, from `swica` or `work_number`; 0
  from `swica` when none were found) and `benefit_data` (`social_security` and `ssi` a month,
  0 for what SSA pays none of, from `ssa_sves`), verified, valid from the application date, with
  `asked_on` the day in Rhode Island. Asked again, the latest answer counts. The only clients
  are `SyntheticIncomeData` and `SyntheticBenefitData`: synthetic numbers only, never in
  production (`409 refused`).
- **Deciding.** `determine` gives the three rules what was found as `income_data`, for the
  people SSA was asked about. When the sources were asked about everyone whose income counts
  (MSP and EAD: those applying and a spouse at home; LTSS: the applicant, as the spouse's income
  is only for the patient share), and the decision waits for wages, Social Security or SSI
  reported, the application is decided again with what was found in their place, as monthly
  income. `abd.income_compatibility` then works as `abd.resource_compatibility` above: the same
  decision either way (for MSP, the same program) takes what was reported as
  `reasonably_compatible`; otherwise it waits for documents (`income-proof`). Income comes first:
  each of its decisions compares the resources too, when the AVS was asked.
- **What isn't compared.** A pension, support, interest or any other income the sources don't
  report still waits for documents.

### Interpretations to confirm (#43)

- Reasonably compatible means the decision is the same either way, for MSP the same program:
  neither the State nor CMS gives a figure by which income decided by the SSI method, or
  resources, may differ, so none is used.
- A statement that already makes someone ineligible stands whatever was found, as for MAGI
  income (210-RICR-30-00-5.9(B)(2)).
- No reasonable explanations are listed for these programs, and no number of days to send
  documents: a decision waits for them rather than denying.

## What is read

- **Evidence:** what was true on the application date, or on the first day of a later month
  decided, as known when the request began. A month before the application is decided on the
  facts at application.
- **Spouses:** both spouses applying are each decided on their own Medicare, with their incomes
  and resources counted together. A spouse at home who isn't applying is deemed (QI, QDWI) and
  is not decided. A spouse who no longer shares the applicant's living group is neither.
- **Ages** come from the birth date; **blindness and disability** from the disability evidence.
- **People are called by their person id.** The log has only the application and determination
  ids.

## Turning income into a month

`msp.application`, like `abd.ead_application`, turns each reported income into a month's income
by the SSI method, which
counts income in the month it is received (20 CFR 416.1111(a), 416.1123(a)). Evidence keeps no
pay dates, so `abd.income.paydays` gives the fewest payments a month can have:

| Paid | A month counts |
|---|---|
| weekly | four payments |
| hourly | the hours of a week × 4 |
| biweekly, semimonthly | two |
| quarterly, twice a year, yearly | the payment ÷ 3, 6 or 12 |

Cents are rounded down, and self-employment is net of business expenses. Counting the fewest
paydays favors the applicant. The State should confirm it (#233). The result goes to
`msp.coverage_month`, and the groups it finds are shown as `values`: `msp_group`,
`eligible_groups` and `undecided_groups`.

## Eligibility

Issue #231. Code: `api/app/services/ssi_eligibility.py`, `api/app/rules/programs/abd/period.py`.
Tests: `api/tests/test_ssi_eligibility.py`. The same for EAD and LTSS applications.

A decision that **passes**, and isn't a [demo](demo-mode.md), grants its person an eligibility
segment ([determinations.md](determinations.md#eligibility-segments)) in its group (`qmb`,
`slmb`, `qi`, `qdwi`; `ead`; `ltss`), from the month decided until `period_end`, which the rule
works out and shows among the `values`:

| The month | `period_end` | Source |
|---|---|---|
| Before the month the application counts as filed | The month after: a period of its own | 42 CFR 435.915(a); 210-RICR-40-05-3 |
| That month or later | Twelve months later, when the renewal is due (`msp.renewal_months`, `abd.renewal_months`, `ltss.renewal_months`) | 210-RICR-40-00-2 §2.9.2(A)(1); 40-05-1 §1.7.2(A)(1)(c); 50-00-4 §4.11(A); 42 CFR 435.916(b) |
| QI | Also no later than January 1 after the year the application was filed. QI can't be decided from an application yet (above), so this waits for that | 40-05-1 §1.7.2(A)(3)(b) |

`granted` lists what each request granted: `person_id`, `determination_id`,
`eligibility_group`, `start` and `end` (the first day after). It is empty for a decision that is
pending, unknown or failed, and for one that gives nothing more than is on record.

**By itself, only ever more.** This function alone never reduces or ends what stands:
- A decision fills the months of its period that aren't covered, and replaces a lesser group from
  then on: QDWI, then QI, SLMB, QMB; EAD, then LTSS. That holds across applications.
- It never takes the place of a group as good or better, from any application.
- A later month on the same application keeps the renewal date of the period it falls in, so
  deciding it again doesn't make the period longer. A month after the period has ended begins a
  new one. A QI period sets no renewal date for another group.
- A decision that fails, or gives less, is recorded here and changes nothing by itself.

**A decision that gives less takes effect through the notice of adverse action instead**
(`app.services.medicaid_changes.MedicaidChanges`, [medicaid-notice.md](medicaid-notice.md#a-decision-that-reduces-or-ends-coverage),
#44): benefits may not be reduced or ended without a notice, at least 15 days ahead in Rhode
Island (42 CFR 431.206, 431.211; `medicaid.adverse_action_days`). Once that notice is recorded as
given in time, it ends what stood and grants the lesser group, if any, from the day it names.

### Interpretations to confirm

| Question | What the system does | Sources |
|---|---|---|
| From when are the twelve months counted? | From the first month of eligibility the decision grants, not the month of application, so a QMB period, which begins the month after, gets all twelve | The regulations say how often, not from when: 40-00-2 §2.9.2(A)(1), 50-00-4 §4.11(A); 40-05-1 §1.7.2(A)(1)(c) "renewable in twelve (12) month periods" |
| May a better group start before a notice? | Yes: nothing is reduced | 42 CFR 431.211 is about actions that reduce or end |

## Citizenship and immigration status

Issue #43. Code: `api/app/rules/programs/medicaid/status.py` (`having_status`),
`api/app/services/application_status.py`. Tests: `api/tests/test_ssi_status.py`. It is the same for
MSP, EAD and LTSS.

**One rule for all of Medicaid.** Each application rule runs MAGI's `magi.immigration_status`
([magi.md](magi.md)) for the applicant. 210-RICR-10-00-3 §3.7(A) limits Medicaid to the statuses it
lists, with no exception for a group; 210-RICR-40-05-1 §1.6.2(A)(1) and 210-RICR-50-00-1
§1.8.3(A)(3)(a) send EAD and LTSS there; and CMS counts the Medicare Savings Programs among the
benefits limited from October 1, 2026 (SHO #26-001, footnote 14 and p. 7). A failure has MAGI's
reason codes and notice texts.

- **Citizens on Medicare, SSI or Social Security disability benefits never document it** (42 CFR
  435.406(a)(1)(iii); SSA 1903(x)(2)). The trace shows `citizenship_documents_waived`. It is for
  citizens and nationals only.
- **Anyone else is covered while they prove it**: 90 days from 5 days after a check that didn't
  confirm it (435.956(a)(5)(ii), (b)).
- **A status nobody gave stays open**, such as one of SSA's Extra Help leads, or the day a
  permanent resident got theirs. It is asked for, never a denial.
- **SSI recipients** are not excepted (210-RICR-40-05-1 §1.6.4(A), from October 1, 2026).
- **A spouse who isn't applying** is never asked for their status (435.907(e)): the form leaves the
  question out, the API takes no answer as none, no source is asked, and it isn't in the decision's
  input.
- **Decisions made before this** hold no `immigration` input and replay as they were.

| Endpoint (`evidence:record`) | |
|---|---|
| `POST …/{id}/status-check` | Asks SSA and SAVE (synthetic only), as for MAGI ([magi-application.md](magi-application.md#electronic-status-checks)) |
| `POST …/{id}/status-proof` | `{"person_id"}`: documents prove the status said |
| `POST …/{id}/status-answer` | `{"person_id", "citizenship_status", "status_since", "prior_status", "military_connection", "source"}`: what they say after filing. `409 already_proved` rather than writing over a proved status |
