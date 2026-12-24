# A person's case view

Part of #48. A worker sees one person in one place: the coverage they have been granted, the
applications they are on, every decision that read facts about them, and every version of every
record about them, whichever application it came with.

Nothing is stored for the view. Applications, determinations and eligibility segments keep the
keys they already have, and the view reads them by person ([ADR 0008](../adr/0008-case-continuity.md):
a case does not re-host them). Code: `app/services/person_case.py`, `app/routes/people.py`,
`frontend/src/pages/PersonPage.tsx`.

## The API

Both reads need `determination:read`, as the history of a SNAP application does: assisters may
not, since the records include matches in the disqualification records. Both answer 404 for a
person who isn't on record.

`GET /v1/people/{person_id}` gives:

- **their legal name today**, or nulls if none is on record;
- **applications** they are on, as the applicant, as someone listed, or as someone who joined a
  SNAP household later. Newest first. `kind` names the worker's pages that show it (`snap`,
  `msp`, `ead`, `ltss`, `magi`). EAD and LTSS share a program, so as in their lists the kind is told by
  the answers the applicant has on record; when it can't be told, `kind` is null and no page is
  offered;
- **coverage**: the eligibility segments on record now, latest first. A period runs from `start`
  until the day before `end`; `ended_by_determination_id` is a later decision that cut it short;
  `goes_on`: Medicaid whose period is over goes on while its renewal is not decided (42 CFR
  435.930(b), [renewal.md](renewal.md#coverage-while-a-renewal-is-not-decided)), worked out on each
  read;
- **determinations** about them (`about_them`) or with facts about them in the snapshot
  (`about_them: false`, for example a spouse whose income counted). Newest first. One that used
  federal tax information is listed by its public columns only; opening it still needs FTI access.

`GET /v1/people/{person_id}/history` gives every version of every record about them, in the shape
of the SNAP history (`RecordHistoryOut`, [snap-answers.md](snap-answers.md)): what was said, what
contradicted it, what settled it, what showed it was not so, and who recorded each version (an
actor id, never a name). It covers:

- every kind of record the SNAP history shows, with these differences:
  - relationships to anyone;
  - no application date: a record that ended long ago is still shown;
  - not who lives or eats with whom. That is said of a household on an application, and that
    application's history shows it;
- the records of the Medicaid applications that SNAP has none of (`MEDICAID_ONLY`): Medicare
  parts (`medicare`), the level of care (`level-of-care`) and assets given away or sold
  (`asset-transfer`).

Not shown: what an application answered about itself (`msp_answers`, `ead_answers`,
`ltss_answers`: whether someone applies, the setting of care). Those are answers to one
application, shown on its pages. Nothing from the IRS is ever shown.

Every read is audited: one disclosure event per table, naming the rows and the columns shown,
never a value.

## The page

`/people/:personId` shows the four parts in that order. A decision made in DEMO MODE carries the
`DEMO` label. Each record lists its versions, oldest first, in the same words as the SNAP answer
pages. Someone else named in a record (a spouse, a co-owner) is "another person" here: their own
case view names them. The page is linked beside each person on the SNAP and SSI-method decide
pages.
