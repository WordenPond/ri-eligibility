# Sign-ins linked to people

Part of #20. An applicant or an authorized representative signs in with their own account. That
account says nothing about who they are on record. A worker links the two, after checking who the
person is, with a one-time code.

Code:
- backend: `app/models/account_link.py`, `app/services/account_links.py`, `app/routes/account_links.py`, migration `0032`;
- frontend: `frontend/src/case/AccountLinks.tsx` (worker), `frontend/src/pages/MyRecordsPage.tsx` (`/my-records`).

## Decisions

Made by the project owner on 2026-12-21:
- **A worker issues a code.** Once they have checked who someone is (in person, by phone, or on
  proof already on record), a worker gives them a one-time code. The person types it in after
  signing in.
- **A representative's code** links them to the person they act for, and only while the
  designation holds.

These are not chosen:
- matching on facts the person types (an SSN and a birth date): weaker than NIST IAL2, and anyone
  who knows them gets in;
- a verified claim from the identity provider: no deployment has one yet.

## What a link shows

Row-level security decides, with the scope `own` (applicants and representatives;
[record-scope.md](record-scope.md)).

| Linked as | Sees |
|---|---|
| Themself | Their own records, and everyone on the applications they made (as the applicant), including people who joined a SNAP household later. Not the applications of others they are only listed on. |
| Representative | The person they act for, while the designation is in force on the day in Rhode Island ([authorized-representatives.md](authorized-representatives.md)). Not the rest of that person's household. |

A record merged into the linked one, or the one it was merged into, counts as the same person.

**A merge ends every link of both records** (decisions of 2026-12-28), as themself or as a
representative, claimed or still waiting, at once (`PersonService.merge`; recorded as an update of
each link, `ended_at` and `ended_by` only). Applicants aren't identity-proofed here, so whoever
filed one of the records, perhaps with someone else's name and an unused number, would otherwise
reach the other record's whole case; and a representative designated for one person would reach
another's. Whoever is that person, or acts for them, asks a worker for a new code. Undoing the
merge doesn't bring an ended link back.

## Codes

- **The code itself.** Twelve letters and digits that can't be misread (no I, L, O, U, 0 or 1),
  shown as three groups of four. Case, spaces and dashes don't matter when it is typed. It is
  shown once, when it is issued. Only a keyed digest (`FieldCipher.blind_index`) is kept, so the
  database alone can't be used to guess it.
- **When it can be used.** Once, until it expires: `ACCOUNT_LINK_CODE_DAYS`, 14 by default.
- **Wrong codes.** A code that is wrong, used, ended or expired gets the same answer, so a guess
  learns nothing. After `ACCOUNT_LINK_TRIES_PER_DAY` wrong codes (5 by default) in 24 hours, a
  sign-in is refused until the day has passed.
- **These are security settings, not policy figures.** No law gives them, so a deployment sets
  its own.
- **Claiming.** `rie_link_account(digest)` claims the code with the owner's rights: until then
  the row isn't the user's to read.
- **Never shown or kept:** the code is never logged, audited or stored, and the sign-in's subject
  is never shown to staff.

## API

| | Who | What |
|---|---|---|
| `POST /v1/people/{id}/account-links` | `account:link` (workers, supervisors) | `{kind: self}` or `{kind: representative, representative: <designation lineage>}`. `201` with the code; `422 not_a_representative` when no designation of theirs is in force under that id |
| `GET /v1/people/{id}/account-links` | `account:link` | Every link, used or not, in force or ended; never the code |
| `POST /v1/people/{id}/account-links/{link}/end` | `account:link` | It shows nothing from now on, and its code can't be used. `404` when none in force |
| `POST /v1/me/account-links` | `own_record:link` (applicants, representatives) | `{code}`. `201` with whom it links; `404 code_not_usable`; `429 too_many_tries` |
| `GET /v1/me/people` | `own_record:read` | Whom this sign-in is linked to |
| `GET /v1/me/people/{id}` | `own_record:read` | The case view ([case-view.md](case-view.md)) of someone this sign-in may see; `404` for anyone else |
| `GET /v1/me/people/{id}/notices` | `own_record:read` | The [notices](#notices) given about them, the latest first; `404` for anyone else |
| `GET /v1/me/people/{id}/notices/{notice}` | `own_record:read` | One of them, as it was given; `404` for one not given about them; `409` when it can't be written again as given |

Issuing, claiming, ending and every wrong code are audited, without the code. Reading the case is
recorded as a disclosure, as on the worker's page.

## Notices

Someone signed in reads the notices of decisions about the people they may see (#42).

- **Only once given.** A notice is listed once a worker recorded it as given
  (`notice_delivery`; [snap-notice.md](snap-notice.md), [medicaid-notice.md](medicaid-notice.md)),
  never before. A reduction or an end waits for its notice, so nobody learns of it online first.
- **As it was given.** Each is written again from its decision, in the language it was given in,
  and the copy a representative was given is that copy. It is shown only if its words are the
  version given (`wording_version`); otherwise `409 wording_changed`, never other words.
- **Whose.** The notices recorded about the person (and any record merged into theirs), as for
  the case view: row-level security decides. A notice that names someone this sign-in may not see
  (a SNAP household's, read by the representative of one of them) is `409 name_missing`: they ask
  their worker for a copy.
- **Audited.** Listing records a read of each giving; reading one also records the decision, the
  names in it and any representative it names, as on the worker's page.
- **Not yet:** the notice that a SNAP period ends and the notice of missed interview. They are
  dated the day they are given and written from the application as it stands then, so they can't
  be written again exactly as given. Nor the notices of NAC matches and restored benefits.

## Pages

- **Online access**, on a person's case (for `account:link`). It lists each link and how it
  stands, and has a button to give the person a code, and one for each representative whose
  designation holds.
- **My records** (`/my-records`). The person types the code, sees whom they are linked to, and
  sees each one's coverage, applications and decisions, and the notices given about them.
  Nothing there leads to a worker's page.
- **A notice** (`/my-records/{person}/notices/{notice}`): when and how it was given, then its
  words, as on the worker's notice page, with the DEMO label when decided in DEMO MODE.

## Not covered yet

- Reporting a change or uploading proof online. Applying online is built
  ([apply-online.md](apply-online.md)): a filing that records the applicant as someone new links
  their sign-in to them without a code.
- Identity proofing (IA-12) by the State's identity provider. A worker checks identity before
  issuing a code.
- Who accessed my record (`rie_access_history`) for the signed-in person.
