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
| `POST /v1/applications` | `person:write` | `201`, `{"filing_id", "people": [{"ref", "person_id"}], "applications": [{"kind", "application_id", "applicant", "people"}]}`. A retry with the same `submission_key` returns the same, with `200`; the same key with other answers is `409 submission_changed` |
| `GET /v1/applications/{filing_id}` | `person:read` | The same, with `application_date` and `submitted_at`. `404` if unknown |

`kind` says where to go next: `/v1/{kind}/applications/{application_id}`.

## Which applications it opens

| `kind` | Asked for with | Who is on it |
|---|---|---|
| `snap` | `snap`: what only SNAP asks (who buys and cooks together, the expenses, the household's answers) | Everyone. The applicant is the one who files |
| `magi` | `"magi"` in a person's `applying_for` | Everyone, up to 12; those who ask are `applying` |
| `ead`, `msp` | `"ead"` or `"msp"` in `applying_for` | One application for each person asking, with the spouse who lives with them. A couple who both ask share one |

- **The applicant of a Medicaid application** is the one who files, if they ask for it; otherwise
  the first person listed who does. So a parent can file for a child and ask for nothing
  themselves (42 CFR 435.907(a)).
- **Long-term services and supports** keep their own application
  ([ltss-application.md](ltss-application.md)): it asks much that no other program does.
- **Which programs to ask for is the household's choice.** Nothing here suggests or chooses one.

## What it asks

The fields are those of the programs' own contracts
([SNAP](snap-application.md), [MAGI](magi-application.md), [MSP](msp-application.md),
[EAD](ead-application.md)), each asked once. Where they differ:

- **`school`** is SNAP's `student`, with its extra answers. MAGI reads the enrollment.
- **`pregnancy`** answers SNAP's question too; `work.pregnant: false` beside it is refused.
- **`income`** has SNAP's `for_person` and the others' `business_expenses`. SNAP's own contract
  doesn't ask for business expenses, but its rules count them when they are on record.
- **`resources`** has one or two `owners`, in equal shares. SNAP's read shows each owner's share.
  It is required, unless only MAGI Medicaid is asked for, which has no resource test
  (42 CFR 435.603(g)).
- **`citizenship_status: declined`** is taken from anyone who doesn't ask for Medicaid, and is
  recorded as declined, never as a status. Someone who asks for Medicaid gives theirs
  (42 CFR 435.406). Those who don't apply may not be made to (42 CFR 435.907(e);
  7 CFR 273.4(b)(2)).
- **`extra_help_filed_on`** and the objection are each person's own.

## What it refuses

Each program's application is made from the household and checked by that program's own contract
before anything is recorded. An error has the place in *this* request, such as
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
| `not_taken_yet` | The message names the program. For EAD and MSP also something owned together with anyone but a spouse at home, since their rules would count all of it |

**To know when using it:** a kind of income that MAGI doesn't take yet, such as a pension, stops
the whole filing while anyone asks for MAGI. File the other programs without it, so that their
date of application isn't lost.

## How it is stored

`application_filing` holds the date, who filed, and the `submission_key`; never a fact. Its
applications point to it with `filing_id`, which is empty for one filed on its own. The API may
insert and read, not change. Social Security numbers are hidden in the hash a retry is compared
by, so their blind indexes are added to it: a retry with another number is a `409`. The MAGI, MSP,
EAD and LTSS contracts do the same.

Every row a response shows is recorded as a disclosure before the commit. Logs have the
application ids only.

## Not built yet

The form for it, saving an unfinished application and resuming it, and authorized
representatives are the rest of #42.
