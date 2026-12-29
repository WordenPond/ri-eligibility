# One application for several programs

Issue #42. Code:
- `api/app/schemas/one_application.py` (the contract), `api/app/services/one_application.py` and
  `api/app/routes/one_application.py`;
- `api/app/services/filing.py`, which files every kind of application;
- migration `0028` (`application_filing`, `application.filing_id`).

Tests: `api/tests/test_one_application.py`.

A worker or assister describes a household once and says who asks for what. The people and their
facts are recorded **once**, as self-attested evidence, and an application is opened for each
program, all in one transaction. After that nothing is new: each application is read, proved and
decided at its own program's endpoints.

The evidence is shared, so income proved for one program is proved for all of them.

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/applications` | `person:write` | `201`, `{"filing_id", "people": [{"ref", "person_id"}], "applications": [{"kind", "application_id", "applicant", "people", "waiting"}]}`. `waiting`: [what never holds up a filing](#what-never-holds-up-a-filing). A retry with the same `submission_key` returns the same, with `200`; the same key with other answers is `409 submission_changed` |
| `GET /v1/applications/{filing_id}` | `person:read` | The same without `waiting`, with `application_date` and `submitted_at`. `404` if unknown |

`kind` says where to go next: `/v1/{kind}/applications/{application_id}`. An applicant files the
same application themself, signed, at `POST /v1/me/applications` ([apply-online.md](apply-online.md));
`GET /v1/applications/{filing_id}` then shows its `signature`. Who signed one that a worker enters
is the optional `signed` ([signed-forms.md](signed-forms.md)).

## Which applications it opens

| `kind` | Asked for with | Who is on it |
|---|---|---|
| `snap` | `snap`: what only SNAP asks (who buys and cooks together, the expenses, the household's answers) | Everyone. The applicant is the one who files |
| `magi` | `"magi"` in a person's `applying_for` | Everyone; those who ask are `applying` |
| `ead`, `msp` | `"ead"` or `"msp"` in `applying_for` | One application for each person asking, with the spouse who lives with them. A couple who both ask share one |

- **The applicant of a Medicaid application** is the one who files, if they ask for it; otherwise
  the first person listed who does. So a parent can file for a child and ask for nothing
  themselves (42 CFR 435.907(a)).
- **Long-term services and supports** (`ltss`, decision of 2026-12-29): each person who asks for
  it answers `people[].ltss` ([below](#long-term-care)) and gets an application of their own.
- **Which programs to ask for is the household's choice.** Nothing here suggests or chooses one.

## What it asks

The fields are those of the programs' own contracts
([SNAP](snap-application.md), [MAGI](magi-application.md), [MSP](msp-application.md),
[EAD](ead-application.md)), each asked once. Where they differ:

- **`school`** is SNAP's `student`, with its extra answers. MAGI reads the enrollment.
- **`pregnancy`** answers SNAP's question too; `work.pregnant: false` beside it is refused.
- **`income`** has SNAP's `for_person` and the others' `business_expenses`. SNAP's own contract
  doesn't ask for business expenses, but its rules count them when they are on record.
- **`resources`** has one or two `owners`, in equal shares, and what is `owed` on it: `value` is
  before subtracting that. SNAP's read shows each owner's share.
  It is required, unless only MAGI Medicaid is asked for, which has no resource test
  (42 CFR 435.603(g)).
- **`citizenship_status: declined`** is taken from anyone who doesn't ask for Medicaid, and is
  recorded as declined, never as a status. Someone who asks for Medicaid gives theirs
  (42 CFR 435.406). Those who don't apply may not be made to (42 CFR 435.907(e);
  7 CFR 273.4(b)(2)).
- **`extra_help_filed_on`** and the objection are each person's own.

## What it refuses

Each program's application is made from the household and checked by that program's own contract
before anything is recorded. A contradiction or a missing answer is refused; what a program can't
count yet is [not](#what-never-holds-up-a-filing). An error has the place in *this* request, such as
`["body", "snap", "expenses", 0, "frequency"]`. If one program refuses, **nothing** is recorded.

Beyond what those contracts refuse:

| `type` | Meaning |
|---|---|
| `nothing_applied_for` | No program is asked for |
| `not_asked` | A person, or an answer, that no program asked for needs. It is refused rather than quietly dropped |
| `answer_needed` | `resources` left out where a program needs it, or a status declined by someone asking for Medicaid |
| `several_spouses` | Someone asking for EAD or MSP lives with more than one spouse |
| `duplicate_ssn` | Two people with one Social Security number |
| `duplicate_kind` | A program named twice for one person |

## What never holds up a filing

Something a program can't count **yet** is no mistake of the household. It never stops the filing,
of that program or of any other: every application asked for is filed on the same day, so its
date of application is kept (42 CFR 435.907, 435.915; 7 CFR 273.2(c)(1)), and everything said is on record. The response
lists it under `waiting` of the application concerned, shaped like an error:
`{"type": "not_taken_yet", "loc": ["body", "income", 0, "type"], "msg"}`.

| What | Waits |
|---|---|
| A kind of income MAGI doesn't take yet (a pension, alimony, "other", ...), pay less often than monthly, or a self-employment loss | `magi` |
| Rent received, a lump sum or a foster care payment, and daily or one-time pay, of the couple | `ead`, `msp` |
| Something the couple owns together with anyone else, since their rules would count all of it | `ead`, `msp` |

`waiting` is for the person filing, so it is in the answer to `POST` (and to a retry) and not in
`GET`. Nothing is stored: **deciding** such an application reads the evidence and is a `409`,
`income_not_taken` or `resource_not_taken`, until the program takes it or the record is corrected.
It is never guessed at, and never a denial. The 12 people MAGI's own form takes are no limit here.

## The form

Staff and assisters with `person:write` enter it at `/apply`. It is the
[SNAP intake form](snap-intake-form.md) with one more step and more questions; what that document
says about errors, retries and entered data staying in memory holds here too. The two forms keep
separate drafts.

Code: `frontend/src/intake/` (`ProgramsStep.tsx`, `medicaid.ts` for what Medicaid asks about each
person, `toOneRequest` in `request.ts`), `frontend/src/lib/oneApplication.ts` and
`frontend/src/pages/OneApplicationPage.tsx`.

- **Programs** is the second step: SNAP for the household, and each kind of Medicaid for each
  person. It says what each program is and suggests none. Steps that no program chosen needs
  (expenses, resources, home) are left out, so the number of steps follows the choice.
- **About each person** asks only what some program chosen needs, and only when it can make a
  difference. The ages are those SNAP's figures give; without them everyone is asked everything.
- **"I don't know" is an answer**, sent as none. Pregnancy is a list of who is, so leaving someone
  out says nothing about them.
- **A Social Security number** can be typed here, since MAGI, EAD and MSP have no page to add one
  later. It is optional, with a hint that says so (42 CFR 435.907(e)), and the review only says
  that it was given.
- **Community engagement** (#46) is not asked here yet. Left out, it stays open: a MAGI adult-group
  application waits for the answer and coverage someone has continues, and a worker records it
  with `POST /v1/magi/applications/{id}/community-engagement`
  ([community-engagement.md](community-engagement.md)). The API takes it on the filing.
- **Someone who declines to give a status** can't ask for Medicaid, and the form says that they can
  stay on the application and that the others can still apply.
- **Afterwards** it lists every application opened, with its number, a link to decide it, and, in
  gentle words, what its program can't count yet. Nothing about who is who stays on the page.

## How it is stored

`application_filing` holds the date, who filed, and the `submission_key`; never a fact. Its
applications point to it with `filing_id`, which is empty for one filed on its own. The API may
insert and read, not change. Social Security numbers are hidden in the hash a retry is compared
by, so their blind indexes are added to it: a retry with another number is a `409`. The MAGI, MSP,
EAD and LTSS contracts do the same.

Every row a response shows is recorded as a disclosure before the commit. Logs have the
application ids only.

## Not built yet

Saving an unfinished application and finishing it later is
[application-drafts.md](application-drafts.md); authorized representatives, asked in a step of their
own before the review, are [authorized-representatives.md](authorized-representatives.md).

## Long-term care

Decision of 2026-12-29: applicants and representatives can ask for long-term services and
supports here, online too. `people[].ltss` (`OneLtssIn`) holds what
[its own contract](ltss-application.md#what-the-application-holds) asks beyond the others: the
setting, medical expenses, assets given away, earlier months and the patient share. People, income
and what they own are asked once, for every program.

- **One application for each person who asks**, with their spouse on it wherever the spouse lives.
  A spouse who doesn't ask is the spouse at home. When both ask, neither is, and each is decided
  alone ([ltss-application.md](ltss-application.md#when-both-spouses-ask)).
- **What nobody knows stays open.** `medical_expenses` and `transfers` left out, and `null` in
  `share.ssi_1619b`, `share.dependent_family` or `share.home.return_certified`, are never taken
  for none or no. A decision asks for them only if they make a difference, and a worker records
  them later ([ltss-application.md](ltss-application.md#answers-after-filing)).
- **The costs of long-term care are its own.** What SNAP counts as an expense isn't used for the
  patient share, nor the other way round: they are kept apart, as monthly amounts in
  `ltss_answers` version 3.
- **On the form** (`frontend/src/intake/care.ts`) it has the steps Long-term care, Things given
  away (only when something was) and Monthly costs. It asks whether the person is married, since a
  husband or wife has to be on the form, wherever they live. It never asks what the State's
  assessment found: a worker records that. Nor does it offer the two reasons that only the State
  can find why a gift causes no penalty (`intended_fair_value`, `not_to_qualify`).
- **Not handled:** spouses who both ask for long-term care and keep two separate homes
  (210-RICR-40-00-3 §3.6.5(A)(1)(a)(2)). A worker has to look at the homes.
