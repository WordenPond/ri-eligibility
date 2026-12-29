# Applying for long-term services and supports, and deciding it

Issue #231. Code: `api/app/schemas/ltss_application.py`, `api/app/services/ltss_applications.py`,
`api/app/routes/ltss_applications.py` and the rule `ltss.application`
(`api/app/rules/programs/ltss/eligibility.py`). Tests: `api/tests/test_ltss_applications.py`,
`api/tests/test_ltss_eligibility.py` and `api/golden/ltss/application.yaml`,
`otherwise_eligible.yaml`. The rules are described in [ltss.md](ltss.md).

It works as the Medicare Savings Program and EAD applications do
([msp-application.md](msp-application.md), [ead-application.md](ead-application.md)) and shares
their code (`SsiApplicationIn`, `SsiApplicationService`). Only what differs is here.

**A pass grants eligibility, not yet enrollment.** A decision that passes grants an `ltss`
segment until its renewal, replacing EAD from then on, as for MSP
([msp-application.md](msp-application.md#eligibility)). Its notice, with the patient share, is in
[medicaid-notice.md](medicaid-notice.md). A new applicant under 65 without Medicare is considered
for the MAGI adult group first, on their MAGI application ([below](#the-magi-adult-group-first)).
Citizenship and immigration status decide as in
[msp-application.md](msp-application.md#citizenship-and-immigration-status).

## The MAGI adult group first

Issue #42. For each month it looks at, `determine` takes the applicant's latest decision of
`magi.application` for that month ([magi-application.md](magi-application.md)), made by then, on
their record or a record merged into it. A worker who finds that the person on a MAGI application
is the LTSS applicant merges that record into the LTSS one. The decisions taken are in the input
as `magi` (month, `adult_group`, `proved`, `determination_id`), so a replay reproduces them, and
each one read is the input `magi_adult_group`, with the determination as its fact.

| The MAGI decision for the month | `magi_adult_group` | LTSS for a month that fails the SSI method | Patient share |
|---|---|---|---|
| None, or unknown | open | unknown | open |
| Passed, in the adult group | `true` | passes | `0` (§1.9(A)(2)(b)(1)) |
| Pending verification, in the adult group | `true`, not proved | pending verification | `0` |
| Pending verification, not in the adult group | open: left out | unknown | open |
| Passed outside the adult group, or failed | `false` | fails, with the SSI method's reasons | worked out |

Left out as well: a [demo](demo-mode.md) decision outside DEMO MODE, and one that used federal tax
information, which a decision on long-term care may not carry (#88). Months before the month of
application are decided by the SSI method whatever MAGI decided ([ltss.md](ltss.md)).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/ltss/applications` | `person:write` | as for MSP |
| `POST /v1/ltss/applications/{id}/determine` | `determination:create` | as for MSP: one determination of `ltss.application`, for the applicant |
| `GET /v1/ltss/applications` | `person:read` | as for MSP (#48) |
| `GET /v1/ltss/applications/{id}` | `person:read` | as for MSP: the spouse is listed, not applying |
| `GET /v1/ltss/applications/{id}/answers` | `evidence:record` | what a decision reads about the applicant's care, and what is still open ([below](#answers-after-filing)) |
| `POST /v1/ltss/applications/{id}/answers` | `evidence:record` | the same, after recording the answers given |
| `GET /v1/ltss/applications/{id}/determinations` | `determination:read` | as for MSP |
| `POST /v1/ltss/applications/{id}/income-proof` | `evidence:record` | as for MSP ([proof](msp-application.md#proof-of-income-and-resources), #43) |
| `POST /v1/ltss/applications/{id}/resource-proof` | `evidence:record` | as for MSP |
| `POST /v1/ltss/applications/{id}/asset-check` | `evidence:record` | as for MSP ([asset checks](msp-application.md#electronic-asset-checks), #43) |
| `POST /v1/ltss/applications/{id}/income-check` | `evidence:record` | as for MSP ([income checks](msp-application.md#electronic-income-checks), #43) |

`determine` takes an optional `{"month": "2026-12-01"}`; without it, the month of application. A
month before it is decided only if the application asked for it. Each endpoint decides, lists
and reads only its own applications; another id is `404`.

## What the application holds

- **People:** the applicant, who applies, and their spouse if they have one. A spouse who isn't
  `applying` is the community spouse wherever they live, so no living group is formed: only the
  spouse relationship. One who is asks for long-term care too
  ([below](#when-both-spouses-ask)). Only the applicant is decided on it.
- **`setting`:** `nursing_facility`, `icf_idd`, `long_term_hospital` or `home_and_community`.
- **`level_of_care`:** what the State's assessment found (`level`, `assessed_by`, `assessed_on`),
  or `null` if it hasn't yet. BHDDH assesses the ICF/IID level, EOHHS the others. Kept in the
  registered fact `level_of_care`, as reported, so not verified.
- **`medicare`:** the applicant's Part A (`premium_free`, `bought`, `none`) and Part B. Parts held
  become `medicare_entitlement` rows; having neither is kept in `ltss_answers`.
- **`income` and `resources`** as for MSP. Only the applicant's income counts; the spouse's is
  recorded for the patient share. The couple's resources count together, with the community
  spouse's allowance.
- **`medical_expenses`:** allowable medical expenses a month, for a spend-down: a `medical`
  expense, `0` if none, or `null` when the applicant can't say yet.
- **`transfers`:** assets the applicant or the spouse (`by`) gave away or sold: the day, the equity
  value, what was received and given back, and the exemption, if one was found. Each becomes the
  registered fact `asset_transfer` of the person who made it, valid from that day. `null` when
  the applicant can't say yet: an empty list says there are none.
- **`retroactive_from`:** the first day of the first month before the month of application to
  cover, if asked.
- **`share`:** what the patient share needs, or `null`, and then the share is left open:
  - `ssi_1619b` and `dependent_family` (yes, no, or `null` while nobody knows, as
    `home.return_certified` can be: the rest is kept, and the share stays open). With dependent family the share stays open:
    an application can't record family members yet.
  - `living` (`own`, `anothers`, `assisted_living`) and `double_room`, for care at home only.
  - `facility` (`name`, `admitted_on`), for care in an institution: an `institutional_stay`.
  - `expenses`: monthly costs of the applicant's or the spouse's home (rent, mortgage, property
    tax, insurance, condominium fees, utilities), and the applicant's health insurance premiums
    and co-payments. Each is a monthly `expense` of whoever pays it. The spouse's utilities
    bring the utility standard.
  - `spousal_allowance_ordered`, with a spouse; `special` (guardianship, legal fees, therapeutic
    employment, ordered payments); `home` (`return_certified`, `someone_at_home`), for a single
    person in an institution, whose home costs are their own home expenses.

  The answers go in `ltss_answers` version 2; those of an application filed with other programs'
  ([one-application.md](one-application.md#long-term-care)), with its costs, in version 3.

## When both spouses ask

Issue #42. Neither is the spouse at home, whether they live together or apart
(210-RICR-50-00-8 §8.4(A)(13); 50-00-6 §6.5.2(A)). Each has an application of their own, with the
other on it as `applying`, and is decided alone:

- **Income:** their own, as a unit of one (40-00-3 §3.5.3(A)(3)).
- **Resources:** what they own, and half of what the two own together, against the limit for one
  person. SSI presumes equal shares when both owners apply (20 CFR 416.1208(c)(3)). Rhode Island
  presumes that all of a joint account is the applicant's (40-00-3 §3.6.5(A)(2)(b)), but may not be
  stricter than SSI (42 CFR 435.601(b)), so that presumption isn't used between them. That is this
  project's reading, which favors the applicants.
- **Assets given away:** by either of them count for both, and once both are eligible but for the
  penalty it is divided between them (50-00-6 §6.6.1(E)(2); 1917(c)(4)). The day the other became
  eligible is read from the latest decisions on their own application, so after the second of them
  is decided, decide the first again.
- **A home** is kept for only one of them, and only when both were admitted on the same day
  (50-00-8 §8.8(A)(1)(d), (2)(a)).

## Answers after filing

Issue #42. Someone who applies can't know what the State's assessment will find, and may not know
their medical bills or what was given away years ago. A worker records it at
`/v1/ltss/applications/{id}/answers` (`app/services/ltss_answers.py`), from the application date,
and decides again. Only what is given is recorded, and nothing if any of it is refused.

- **`level_of_care`** with `proof: document` is verified, which a decision needs before it grants
  anything. A verified one changes only with a document.
- **`part_a`, `part_b`** are added when none is on record. Ending a part is a change, refused with
  `409 on_record`.
- **`medical_expenses`** are answered once, while open.
- **`transfers`** adds to those on record; an empty list says there are none. **`exemptions`**
  says why one on record causes no penalty, once the State finds a reason (50-00-6 §6.6(B)(1)),
  or takes a reason back. A reason the applicant gave is their word until a document shows it:
  the burden of proof is theirs (50-00-6 §6.6.2(A)). Until then the decision waits
  (`pending_verification`), and the gift is not counted against them.
- **`share`** is answered all at once, in place of what was said. **`setting`** can change; since
  each setting asks other questions about the share, a share already answered is needed again with
  it (`409 answer_needed`).

What was on record before stays in the history. Reading the answers is recorded as a disclosure.

## What is read

As for MSP, with: the applicant's age on the last day of each month, from the birth date; the
latest `level_of_care`; Medicare; the applicant's monthly medical expenses; the transfers of both
spouses; and the setting and `retroactive_from` from `ltss_answers`. For the share: the answers,
the monthly costs, the stay and, for care at home, the day of the decision as the day eligibility
is determined. A cost on record that isn't monthly is refused with `409 expense_not_monthly`,
never turned into a month by a guess. The values shown are `countable_income`, `penalty_end`,
`patient_share`, `medical_expenses_carried_forward` and, for an earlier month,
`months_before_application`.

## The worker's screens

Issue #48. The pages of the Medicare Savings Programs
([msp-application.md](msp-application.md#the-workers-screens)) with the program `ltss`:
`/ltss/apply`, `/ltss/applications` and `/ltss/applications/{id}`. Their words are under `ltss`
in `frontend/src/i18n/locales/{en,es}.json`; what the form adds is in
`frontend/src/ssi/LtssSections.tsx`. What differs:

- The spouse is asked about wherever they live, and whether they ask for long-term care too: then
  another application is entered for them.
- After the applicant: their Part A and Part B, which may be left open; where they will get care;
  and whether the State has assessed the level of care, and what it found. Who assessed it follows
  from the level, since BHDDH assesses the ICF/IID level and EOHHS the others, so it isn't asked.
- After resources: medical expenses a month (`0` if none, empty if not known yet); assets given away or sold, with an
  exemption only if one was found; the first month before the application to cover, if asked;
  and whether to enter the patient share's answers now. Without them the share is left open. With
  them: 1619(b) and dependent family; where someone at home lives, and a double room in assisted
  living; the facility and the day admitted, both or neither, for care in an institution; monthly
  costs, where health insurance is only the applicant's; an allowance ordered for the spouse;
  special needs; and, for a single person in an institution, their home, both answers or neither.
- The page of an application has a panel for [answers after filing](#answers-after-filing)
  (`frontend/src/ssi/LtssAnswers.tsx`), for who records evidence.
- A decision is told apart from an EAD one, which shares its program, by its rule
  (`ltss.application`). Its view shows the patient share and the medical expenses carried forward,
  and, after a penalty for transferred assets, the day long-term care can be paid from:
  `penalty_end` is that first day ([ltss.md](ltss.md)). A `409 expense_not_monthly` is said in
  words.
- What a decision grants is named `ltss`, "Medicaid long-term services and supports".
