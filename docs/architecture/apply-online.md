# Applying online

Part of #20 and #42. An applicant signs in and fills in the
[one application for several programs](one-application.md) themself: SNAP, Medicaid by the MAGI
method, Medicaid for elders and adults with disabilities (EAD), and the Medicare Savings Programs
(MSP). They sign it, and it is filed. An authorized representative does the same for someone who
named them ([below](#as-a-representative)). Long-term care can be asked for too
(decision of 2026-12-29, [one-application.md](one-application.md#long-term-care)).

Code:
- backend: `app/models/online_application.py`, `app/schemas/online_application.py`,
  `app/services/online_applications.py`, `app/routes/online_applications.py`, migrations `0037` and `0040` (`signed_as`);
- frontend: `frontend/src/pages/ApplyOnlinePage.tsx` (`/my-records/apply`), the intake form in its
  `online` slot (`frontend/src/intake/`), `frontend/src/lib/onlineApplication.ts`.

## Decisions

Made by the project owner on 2026-12-22:

- **All five programs** of the one application are on the form: SNAP, MAGI, EAD and MSP, and LTSS
  since the decision of 2026-12-29.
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
| `signature.name` | The name of whoever signs, as they typed it. Not blank; at most 200 characters. |
| `signature.attested` | `true`: they agreed to the attestation. |
| `signature.attestation` | Which wording they agreed to (`2026-12-22`, or a representative's, `2026-12-29-rep`), which says who signed. The words are in the form's `applyOnline.sign.attestation` and `applyOnline.sign.representative.attestation`, in English and Spanish. A changed wording is a new value, never an edit, so what someone agreed to can always be read again. |
| `signature.language` | `en` or `es`: the language it was shown in. |

- **The date of application** is the day it is received, in Rhode Island (`received_on`), whatever
  date the form sends. An applicant can't date it earlier.
- **Who signs** is the application's `applicant`, the one person a self link can be made to, or
  their representative.
- **Checks** are those of `POST /v1/applications` ([one-application.md](one-application.md)).
  What a program can't count yet never holds up the filing.
- **The response** is that of `POST /v1/applications`, plus `linked`: whether this sign-in now sees
  the applicant under My records.
- **A worker** reading the filing (`GET /v1/applications/{id}`) sees `signature`: who signed (`signed_as`:
  `applicant` or `representative`), the name typed, the wording and language, and when. A filing a
  worker entered has none; who signed that is recorded as [signed-forms.md](signed-forms.md) says.

### As a representative

Someone with the role `authorized_representative` files the same form for the person they act for,
who is its `applicant` (42 CFR 435.907(a), 435.923(b); 7 CFR 273.2(n)(1)).

- **They are named on it.** For each program asked for, `representatives` has a designation by the
  name they sign with: for Medicaid, one that lets them sign the application or act in all other
  matters, for any of the people applying; for SNAP, one to apply for the household. Otherwise
  `422 not_designated_medicaid` or `not_designated_snap`. Upper and lower case and spaces don't
  matter. What the law refuses is refused as on any form
  ([authorized-representatives.md](authorized-representatives.md)).
- **They sign other words**: that they may sign for this person, and that what they say is true as
  far as they know. A sign-in that holds only one of the two roles can't sign as the other (`422
  wrong_signer`).
- **What this doesn't prove**: the form only says that the person named them. The designation is
  recorded as `self_attested`, and the worker sees that a representative signed.
- **They are never linked by filing.** They see what they file while it is being filed, and
  nothing afterwards, until a worker checks the designation and gives them a representative's code,
  which works only while it holds ([account-links.md](account-links.md); decision of 2026-12-21).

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

All need `own_application:file`, which applicants and authorized representatives hold.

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

A representative sees the same form, worded for the person they act for. The step **Authorized
representatives** asks them to add themself for each program asked for; what they said on one is
filled in on the next. A sign-in with both roles is first asked whom this application is for.

## Not covered yet

- A filing by someone already linked still records them as a new person, for a worker to merge.
- Identity proofing (IA-12) by the State's identity provider: it would let someone already on
  record be linked without a worker.
- No person has reviewed the attestation's wording yet.
- An applicant's draft never expires: it is kept until filed or discarded, as staff drafts are.
