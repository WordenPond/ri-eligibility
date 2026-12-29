# Who signed

Issue #42. An application and a Medicaid renewal form are signed under penalty of perjury. What is
filed online is signed there ([apply-online.md](apply-online.md)). For what a worker takes in on
paper, by telephone or by other electronic means, the worker records who signed it.

Code: the fact type `signed_form` (`api/app/facts/types.py`), `api/app/services/signed_forms.py`,
`api/app/routes/signed_forms.py`, `api/app/schemas/signed_form.py`;
`frontend/src/lib/signedForms.ts`, `frontend/src/case/SignedFields.tsx` and `SignedFormsPanel.tsx`.
Tests: `api/tests/test_signed_forms.py`, `SignedFormsPanel.test.tsx`.

## What the law asks

| | Medicaid | SNAP |
|---|---|---|
| Signature | Applications under penalty of perjury (42 CFR 435.907(f)); renewal forms the same way (435.916(a)(3)(i)(B)) | A form must be signed to set a filing date, and no household is certified without one (7 CFR 273.2(c)(7)(i)) |
| Who | The applicant, an adult in their household or family, someone acting responsibly for a minor or incapacitated applicant, or an authorized representative (435.907(a)) | An adult member of the household or an authorized representative ((c)(7)(iv)) |
| How | Electronic, by telephone and recorded, or handwritten and sent electronically have to be accepted (435.907(f)) | In writing, always, and an X is valid for someone who can't sign with a name ((c)(7)(ii), (vi)); electronic, telephone and gestured signatures where the State accepts them, or civil rights laws need it ((iii), (vii)–(ix)) |

## What is recorded

`signed_form`: `applications` (every application one filing opened), `form` (`application` or
`renewal`), `signed_as` (`applicant`, `household_member`, `responsible`, `representative`), `name`,
`method` (`handwritten`, `telephone`, `electronic`) and `signed_on`. A renewal form also has the
`month` it renews and `received_on`, the day it came.

- **About whom:** whoever applied; for a renewal, each person whose coverage the month renews.
- **With the application:** the optional `signed` of `POST /v1/applications`,
  `/v2/snap/applications`, and the MSP, EAD, LTSS and MAGI applications. The staff's forms ask it
  last. SNAP's version 1 doesn't change, and an application filed online has its own signature.
- **Afterwards:** `POST /v1/signed-forms/{application_id}` (`evidence:record`). An application has
  one signature (`409 already_signed`); a renewal form can come more than once.
- **Read:** `GET` of the same (`determination:read`), recorded as a disclosure: the online
  signature, the forms on record, and the representatives who may sign.
- **In error:** `POST /v1/signed-forms/{application_id}/{id}/retraction`; its history is kept.

## What it changes

- **Nothing waits for it.** An application without a signature keeps its date and can be decided.
  The decide page says that it is missing and, for SNAP, that a household can't be approved without
  one.
- **A representative** is checked by name, on each read (`named`), against the designations in force
  on the day they signed. The page says when nobody had named them, and links to where a worker
  records it; once it is recorded, the warning goes.
- **A renewal form counts as sent on the day it came**, so one that came within the 90 days after
  coverage ended is decided again ([renewal.md](renewal.md#reconsideration)).
- **It is no change in circumstances** for the [task queues](task-queues.md).

SNAP has no renewal form here: a household is recertified by another application
([snap-recertification.md](snap-recertification.md)), which has its own signature.

## Questions for the project owner

- Should a SNAP approval be refused while no signature is on record? 7 CFR 273.2(c)(7)(i) says a
  household may not be certified without a signed form. Today the page only says so.
- For SNAP, a State that accepts telephone or gestured (sign language) signatures says so in its plan
  of operation, and a telephone signature needs an audio recording linked to the application
  (273.2(c)(7)(viii), (ix)). We have not found whether Rhode Island's plan does. `telephone` can be
  recorded; a gestured signature has no choice of its own yet.
