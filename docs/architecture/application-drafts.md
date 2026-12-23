# Applications saved to finish later

Part of #42. A worker or assister can save an application they are entering, in either intake form
(SNAP, or [several programs](one-application.md)), and anyone who enters applications and sees it
can finish it later. Code: `app/models/application_draft.py`, `app/services/application_drafts.py`,
`app/routes/application_drafts.py`; `frontend/src/intake/saved.ts`, `SaveLater.tsx`,
`frontend/src/pages/UnfinishedApplicationsPage.tsx` (`/apply/unfinished`).

An applicant who applies online saves theirs apart, in `own_application_draft`, where nobody else
sees it, staff included ([apply-online.md](apply-online.md#saved-to-finish-later)).

## Decisions

Made by the project owner on 2026-12-21:

- **Anyone who may enter applications (`person:write`) may finish or throw away anyone's**, not
  only the person who saved it: staff and assisters alike. A hand-off between colleagues needs no
  supervisor.
- **Who sees which** (#20, [record-scope.md](record-scope.md), decided the same day): staff see
  every draft. An assister sees the drafts they saved, and one a colleague handed over by its
  link (`/apply/unfinished/<key>`, "Copy its link" on the list). The key is random, so having it
  is being handed the draft. Row-level security enforces it, through the key the API holds for
  the transaction (`rie.draft_key`, `hold_key`). Once the assister saves it, it is on their list.
- **Shared within the organization that started it** (decided 2026-12-22): a draft keeps the
  organization of whoever started it (`organization_id`), and everyone who belongs to that
  organization now sees it on their list. Organizations and their members are kept in the
  database by an account admin ([organizations.md](organizations.md)). The database stamps the
  organization on each new draft from the starter's membership (a trigger calling `rie_org()`),
  whatever the insert says, and the API can't change it. Someone who belongs to none shares with
  nobody this way; staff belong to none and see every draft anyway. When a membership ends or
  the organization is deactivated, that person stops seeing its drafts at once. Drafts started
  before this have none, so they stay as they were.
- **Social Security numbers are masked** (decided 2026-12-22) for anyone who may not reveal
  identifiers (`identifier:reveal`), including whoever typed the number: an opened draft shows
  `•••-••-1234` (or no digit of a number typed only in part). Staff who may reveal see it whole,
  and the audit event of that read lists `content.ssn`. The mask never replaces the number:
  - **Saving** a mask back unchanged keeps the number on record (`unmask`). A mask that isn't the
    mask of the number at that place is refused, 422 `masked`; typing all nine digits replaces it.
  - **Filing** the multi-program form with a mask files the number in the draft it comes from
    (the same `submission_key`, the same person `ref`), so an assister can finish what a colleague
    typed without seeing it. A mask with no such draft or number is refused, 422 `ssn_invalid` on
    that person's number, and the form asks for it again. Once filed, the draft is erased, so a
    retry must send the number itself. SNAP's form takes no number at filing.
  - The form accepts a mask as an answer and says, under the field, that the number is kept.
- **A saved application is kept until it is filed or thrown away**, with no time limit. No law or
  Rhode Island rule we found gives one, and every figure here has to be cited. So that none is
  forgotten while the household's days run, each is listed on Work waiting
  ([task-queues.md](task-queues.md)) as well as on its own page.

## What a draft is

A draft is not evidence and records no fact about anyone: it is what was typed into the form, kept
so it can be typed no further. Nothing in it counts for anything until the application is filed,
when the form sends it to the program's own contract like any other filing.

- **Its id is the form's `submission_key`** (#127). Filing the application with that key closes
  the draft in the same transaction (`close_filed`, called by `file_application` and by the filing
  for several programs), so a draft never outlives its application. A copy still open somewhere,
  filed again, is the same application: the key records it once.
- **What was typed is encrypted** with the PII key (`FieldCipher`, AES-GCM), bound to the draft, in
  two parts: the people's names, which the list shows, and everything else, which only opening the
  draft decrypts. The form's own JSON is stored as it is; the API never reads it.
- **Closing erases it.** A draft filed or thrown away keeps its dates and actors for the audit
  trail, and nothing that was typed; the database refuses a closed row with any of it, or an open
  one without it. The API may update the columns a save or a close changes; it can't delete.
- **Who completed it is recorded.** Since anyone may finish anyone's draft, the row keeps three
  actor ids, never names: `created_by`, `saved_by` (the last save) and `closed_by`, whoever filed
  the application or threw the draft away. The closing audit event (an `update` whose fields
  include `closed_at` and `closed_by`) has the same actor, with the purpose, request id and time.
  The database refuses a closed draft without `closed_by`, or an open one with it. Filing again
  from a copy still open changes nothing: the draft keeps the first to file it. Drafts closed
  before `closed_by` existed took it from their closing audit event (migration 0033).
- **The application date** is kept apart, as typed, when it is a date: the list and Work waiting
  put the oldest first, since a household's days run from it. Filing later keeps that date.
- **Two people at once:** each save says the `version` it was opened at. A save over a later one
  is refused as `stale`, and the worker chooses: save theirs in its place, or open what was saved
  and lose what they typed since. A save resent after its answer was lost (the same content, by an
  HMAC kept with the draft) is no conflict.

## The API

| Endpoint | Permission | Returns |
|---|---|---|
| `GET /v1/application-drafts` | `person:write` | `{"drafts": [{"submission_key", "form", "version", "application_date", "names", "created_at", "saved_at", "saved_by_you"}]}`, open drafts, the oldest application date first, then those without one |
| `GET /v1/application-drafts/{key}` | `person:write` | The same for one, with `content`. `404` if unknown; `410` once filed or thrown away |
| `PUT /v1/application-drafts/{key}` | `person:write` | `{"form", "version", "application_date", "names": [{"given_name", "family_name"}], "content"}` saved: `201` the first time (`version` 0), then `200`, with `{"submission_key", "version", "saved_at"}`. `409 stale` over a later save; `404` for a version it never had, or a draft of the other form; `410` once closed; `422 too_large` past 512 KiB of JSON |
| `POST /v1/application-drafts/{key}/discard` | `person:write` | `204`: thrown away, what was typed erased. `404`, `410` as above |

Who saved it is an actor id, never a name, and is never shown: `saved_by_you` says only whether the
latest save was the caller's own. Every save is audited as a create or an update, and every list
and opening as a disclosure (names only for the list; the content too for an opening), with data
classes `pii` and `phi`, since what was typed may say who is disabled or pregnant. Nothing about a
draft is logged.

## The form

- **"Save to finish later"** is beside Back and Next on every step. Nothing has to be complete to
  save. The line under the buttons says when it was saved, or that it changed since, and links to
  the list. Leaving the page warns only about what isn't saved.
- **The list** (`/apply/unfinished`, also in the menu) shows the names typed, the form, the
  application date and when it was last saved and whether by you. **Finish it** opens the draft in
  its own form, at the step where it was left; if that form holds answers not saved, it asks
  first. **Throw it away** asks first.
- What the form reads back is checked (`restore`): the other form's draft, or a shape it doesn't
  know (`format`), is not opened. Anything a later form asks that the save doesn't have starts
  empty, as in a new application, and a step no longer asked starts it from the beginning.
- What was opened lives in the form's state as before ([snap-intake-form.md](snap-intake-form.md)):
  never in web storage, and the list is read with `gcTime: 0`.

## Not built yet

Authorized representatives, the rest of #42. An applicant who saves their own application needs the
applicant portal (`own_record:read`, #20).
