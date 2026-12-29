# Applying online

Part of #20 and #42. An applicant signs in and fills in the
[one application for several programs](one-application.md) themself: SNAP, Medicaid by the MAGI
method, Medicaid for elders and adults with disabilities (EAD), and the Medicare Savings Programs
(MSP). They sign it, and it is filed. Long-term services and supports keeps its own application,
entered by a worker ([ltss-application.md](ltss-application.md)).

Code:
- backend: `app/models/online_application.py`, `app/schemas/online_application.py`,
  `app/services/online_applications.py`, `app/routes/online_applications.py`, migration `0037`;
- frontend: `frontend/src/pages/ApplyOnlinePage.tsx` (`/my-records/apply`), the intake form in its
  `online` slot (`frontend/src/intake/`), `frontend/src/lib/onlineApplication.ts`.

## Decisions

Made by the project owner on 2026-12-22:

- **All four programs** of the one application are on the form. LTSS is not.
- **A sign-in is linked only to someone new.** When the filing records the applicant as a new
  person, the applicant's sign-in is linked to them as themself
  ([account-links.md](account-links.md)). When their Social Security number is already on someone's
  record, it is not: a worker checks who they are and gives them a code (NIST SP 800-63A IAL2 is not
  met by facts a person types).
- **The signature is a typed name and an attestation** under penalty of perjury. Both are recorded,
  with the time and the sign-in (7 CFR 273.2(c)(1); 42 CFR 435.907(a), (f)).
- **An applicant's own drafts** are encrypted, seen only by the sign-in that saved them, and erased
  once filed or discarded.

## Filing

`POST /v1/me/applications` takes the one application's contract, plus:

| Field | |
|---|---|
| `submission_key` | Required. A retry with it returns what it filed (`200`), and filing closes the draft saved with it. |
| `signature.name` | The applicant's name, as they typed it. Not blank; at most 200 characters. |
| `signature.attested` | `true`: they agreed to the attestation. |
| `signature.attestation` | Which wording they agreed to (`2026-12-22`). The words are in the form's `applyOnline.sign.attestation`, in English and Spanish. A changed wording is a new value, never an edit, so what someone agreed to can always be read again. |
| `signature.language` | `en` or `es`: the language it was shown in. |

- **The date of application** is the day it is received, in Rhode Island (`received_on`), whatever
  date the form sends. An applicant can't date it earlier.
- **Who signs** is the application's `applicant`, the one person a self link can be made to.
- **Checks** are those of `POST /v1/applications` ([one-application.md](one-application.md)).
  What a program can't count yet never holds up the filing.
- **The response** is that of `POST /v1/applications`, plus `linked`: whether this sign-in now sees
  the applicant under My records.
- **A worker** reading the filing (`GET /v1/applications/{id}`) sees `signature`: the name typed,
  the wording and language, and when. A filing a worker entered has none.

### When a sign-in is linked

All of these must hold:

1. a Social Security number was given for the applicant;
2. it went on their new record, which happens only when it is on nobody's record yet
   (`rie_identifier_taken`; an identifier has one owner);
3. this sign-in has no self link in force already: one sign-in is one person.

Otherwise nothing is linked, and the applicant is told that a worker can check who they are and
give them a code. A new person record is made for every filing; a worker merges duplicates as usual
([person-identity.md](person-identity.md)).

Row-level security holds the same line beneath the API: anyone but staff can add only a link of
their own sign-in, as themself, to someone they recorded (migration `0037`).

### What the applicant sees

Applicants have the scope `filed` as well as `own` ([record-scope.md](record-scope.md)): like an
assister, they see the people on the applications they filed, which is what they typed, and what
was decided about those records. Once linked, they also see what `own` shows.

### How many a day

A sign-in may file `ONLINE_FILINGS_PER_DAY` applications (3 by default) in any 24 hours; past that,
`429 too_many_filings`. A retry of one already filed doesn't count. Filings of one sign-in are
counted one at a time (an advisory lock), so two at once can't both pass.

This is a security setting, not policy. Whether a sign-in is linked says whether the number it gave
is on someone's record; the limit, multi-factor sign-in ([authentication.md](authentication.md)) and
the filing itself (a recorded application, signed under penalty of perjury, with the sign-in)
are what keep that from being used to search numbers.

### How many numbers

A filing may list up to 50 people, and every Social Security number on it is compared with every
record. So the numbers are counted too, apart from the filings (decision of 2026-12-29; NIST AC-7,
SI-10): a sign-in may give `ONLINE_SSN_LIMIT` numbers (20 by default) in any
`ONLINE_SSN_WINDOW_MINUTES` (24 hours), enough for the largest MAGI household (12) and a filing sent
again after a mistake.

- **All of a filing's, or none.** They are counted before any is compared, each audited as a search
  (fields `value:ssn` and `online_filing`), after the filings limit. Past the limit the filing is
  refused with `429 too_many_numbers`, one refusal audited, nothing recorded, and `Retry-After`
  says when that many will fit. A filing with more numbers than the limit itself has no
  `Retry-After`: it never fits, and goes through a worker.
- **What doesn't count:** a retry of a filing already recorded (nothing new is compared), and a
  person with no number.
- The count is `app/services/number_limit.py`, shared with workers' SSN answers and Medicare
  numbers, each counted apart ([snap-answers.md](snap-answers.md#how-many-numbers)).

## Saved to finish later

One at a time for each sign-in. Unlike staff drafts ([application-drafts.md](application-drafts.md)),
they are kept in their own table, `own_application_draft`, whose row-level security has no
`all`: nobody but the sign-in that saved one sees it, not staff, not auditors, not this system's
jobs. It is not on the task queues.

| | |
|---|---|
| `GET /v1/me/application-draft` | The one saved, with what the form holds; `404` if none. A disclosure is recorded. |
| `PUT /v1/me/application-draft/{key}` | `{version, content}`: save over the version it was opened at (0: never saved; `201` then). `409 another_draft` while another is saved; `409 stale` if saved since, unless the same save is resent; `404` if unknown; `410` once filed or discarded. |
| `POST /v1/me/application-draft/{key}/discard` | Erase it. `204`; `404` if unknown; `410` once filed or discarded. |

What the form holds is encrypted with the PII key, bound to the draft (`FieldCipher`), and never
read by the API. Filing with its key, or discarding it, erases it: the row keeps only its dates and
how it was closed, and the database refuses a closed row that holds anything typed.

The signature is never saved with a draft: it is given when the application is filed.

## Every route

All need `own_application:file`, which only applicants hold. A representative applies through a
worker for now.

| | |
|---|---|
| `POST /v1/me/applications` | File it, signed |
| `GET /v1/me/intake-ages?on=` | The ages at which answers can matter, as `GET /v2/snap/intake-ages` gives staff: policy figures, nobody's data |
| `GET`, `PUT`, `POST …/discard` under `/v1/me/application-draft` | Saved to finish later |

Filing, signing, linking, saving, opening and discarding are all audited; nothing typed is logged.

## The page

**Apply for benefits** (`/my-records/apply`), linked from My records for those who may apply. It is
the one application's form, in the applicant's own words where the staff's differ:

- there is no date of application to give;
- the review ends with the attestation, a box to agree to it, and the name to type; the button is
  **Sign and submit**;
- a save says only the applicant can see it, and the page offers to continue it or throw it away
  when they come back;
- once filed, it lists each application and its number, and either leads to My records or says how
  to be linked.

## Not covered yet

- Applying as an authorized representative, or for long-term services and supports, online.
- A filing by someone already linked still records them as a new person, for a worker to merge.
- Identity proofing (IA-12) by the State's identity provider: it would let someone already on
  record be linked without a worker.
- No person has reviewed the attestation's wording yet.
- An applicant's draft never expires: it is kept until filed or discarded, as staff drafts are.
