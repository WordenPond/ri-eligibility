# Authorized representatives

Part of #42. Someone a person names to act for them in Medicaid, or a SNAP household names to apply
or get benefits for it. Code: the fact type `authorized_representative` (`app/facts/types.py`),
`app/services/representatives.py`, `app/routes/representatives.py`; copies of notices in
`app/services/notices.py` and `app/notices/medicaid.py`; `frontend/src/case/Representatives.tsx`,
the intake step in `frontend/src/intake/steps.tsx`.

## Decisions

Made by the project owner on 2026-12-21:

- **A representative is a designation, not a person on record.** It is a fact about the person
  represented, with the representative's name, organization and mailing address in it. Nobody is
  added to anyone's household, and no program household ever counts a representative.
- **The first slice covers copies of notices**: designations are recorded, changed and ended on the
  intake form and through a worker request, with every legal limit below checked, and are shown on
  the person's case view. A Medicaid representative who may receive notices gets a copy of each
  one.

## The law

| | Medicaid | SNAP |
|---|---|---|
| Who names them | The applicant or beneficiary, with their signature in any form 435.907(a) accepts (42 CFR 435.923(a)(1), (f)) | The head of household, the spouse or another responsible member, in writing (7 CFR 273.2(n)(1); 218-RICR-20-00-1 §1.2.11(A)(1), (C)) |
| Also counts as one | A court order of guardianship, or a power of attorney (435.923(a)(2)) | — |
| What they may do | Sign the application, complete renewals, receive copies of notices, act in all other matters: any of them (435.923(b)) | Apply for the household (n)(1), or get its benefits (n)(2), and is issued an EBT card (§1.2.11(A)(2)) |
| How long | Until the person, the representative, or a change in legal authority ends it (435.923(c)) | Not stated |
| Who can't | A provider, staff member or volunteer until they affirm confidentiality (435.923(e)) | Agency staff in certification or issuance, and stores that take SNAP, without a designated official's written approval that no one else is available ((n)(4)(i)(A); §1.2.11(D)(1)); someone disqualified for fraud, while it lasts (§1.2.11(D)(2)); a homeless meal provider for a homeless household ((n)(4)(i)(D)) |

210-RICR-10-00-3 names representatives only in passing (§3.5(A), (B)(1)(a); §3.7(F)(3), (G)(4)),
so the federal rule governs Medicaid.

## How it is checked

- **What the fact type refuses**: a Medicaid designation that may do nothing, a SNAP one for no
  purpose, or one that mixes the two programs' answers.
- **What the law refuses** (`AuthorizedRepresentativeV1.refusals`, one problem a limit, all at
  once): `confidentiality_not_affirmed`, `written_approval_needed`, `representative_disqualified`,
  and `future_date` for a designation not signed yet. Disqualification isn't kept: the worker says
  so when recording, and it refuses a SNAP designation only. Rhode Island leaves out the federal
  exception for when no one else is available ((n)(4)(i)(B)), so none is made.
- **A homeless meal provider** isn't asked about: nothing on record says a household is homeless
  and who feeds it. A worker doesn't record such a designation.
- **SNAP's number of households a representative may serve** is not limited in Rhode Island
  (§1.2.11(A)(3)).

## Recording

- **On the application for several programs** ([one-application.md](one-application.md)), an
  optional step before the review. A Medicaid representative is for someone who applies for
  Medicaid; a SNAP one is the household's and is recorded about the applicant. One signed after
  the application date is refused there as `after_application`: it wasn't part of the
  application, and a worker records it on the person's page. Recorded as `self_attested`, in force
  from the day it was signed.
- **By a worker** (`evidence:record`), on the person's case view:
  - `POST /v1/people/{id}/representatives` records one (`source`: a signed document, the person's
    word, or found by the worker). `201` with it; `422` with every reason the law refuses it.
  - `GET /v1/people/{id}/representatives` (`person:read`) lists every designation as now believed,
    in force or ended, on this record and every one merged into it. A disclosure is recorded.
  - `POST /v1/people/{id}/representatives/{lineage_id}/end` ends it from a day, past or coming
    (435.923(c)): it stays on record with that end. Ended on its first day, it was never in force
    and is no longer listed. `404` when none of theirs holds that day.
- SNAP's own application doesn't ask: a SNAP household's representative is recorded on the
  applicant's page.

Nothing about a representative is logged; the names and address are personal data like any other
fact (`pii`), and reading them is audited.

## Copies of notices

A Medicaid representative who may receive notices ((b)(3)), or act in all matters ((b)(4)), gets a
copy of every Medicaid notice about the person (MSP, EAD, LTSS and MAGI) dated while they hold it.

- `GET /v1/determinations/{id}/notice` lists them in `copies`. With `representative` (the
  designation's lineage), it is that representative's copy: addressed to them, opening with whose
  notice it is (wording `copy`, cited to 435.923(b)(3)), and otherwise the same notice. `409
  not_a_representative` for anyone else.
- `POST …/notice/given` with `representative` records that copy as given, on its own row of
  `notice_delivery` (`representative_lineage_id`; empty for the household's).
- **A reduction or an end waits for every copy.** The change takes effect once the household and
  each representative due a copy were given it, each in time; it happens once, at the last of them.
  The household's notice alone is enough under no reading we found; this is the reading that
  favors the person, since a representative who handles their affairs is told before coverage
  changes.
- **Who is due a copy** is settled when the household is first given its notice: someone
  designated after that doesn't hold up a change already under way, and can't be added to it.
  Before then, whoever holds a designation on the notice's date is due one.
- **SNAP**: 7 CFR 273.2(n) gives a representative no copies of notices, and no Rhode Island rule we
  found does either. SNAP notices go to the household only.

## Not covered yet

- Changing what a representative may do is ending one designation and recording another.
- A representative's own sign-in (`rep1`, role `authorized_representative`) sees the person they
  act for once a worker gives them a code, while the designation holds
  ([account-links.md](account-links.md), #20). They can file and sign an application online
  ([apply-online.md](apply-online.md#as-a-representative)); renewing online is not built yet.
- An application filed online says who signed it; for one a worker takes in, and for a renewal form,
  the worker records it, and the page says when nobody had named that representative to sign
  ([signed-forms.md](signed-forms.md)).
