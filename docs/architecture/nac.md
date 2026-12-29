# National Accuracy Clearinghouse (NAC)

The NAC is FNS's interstate system for finding people who get SNAP in more than one State in the
same month (7 CFR 272.18, 87 FR 59650). Every State uploads its participants each working day and
queries the NAC before it approves someone. This repository connects to no real NAC, and can't:
the only client is a synthetic stand-in (#37).

## What exists

| Part | Where | What it does |
|---|---|---|
| The daily upload | `app/services/nac.py` (`NacUploads`) and `python -m app.nac upload [YYYY-MM-DD]` | Sends everyone approved for SNAP in the month of the day given |
| The synthetic NAC | `SyntheticNac` in the same file | Keeps what it is sent in memory. Refuses any Social Security number outside the synthetic ranges, and refuses to run in production |
| Vulnerable individuals | Fact type `nac_vulnerable_individual` ([fact-types.md](fact-types.md)) | Whether someone is one, and whether they said so or the State found it. Never why |
| Queries and matches | `app/services/nac_queries.py`, `app/routes/snap_nac.py`, fact type `nac_query` | Query about the people on an application, record each match, and resolve it |
| The notice of match results | `app/notices/snap_nac.py`, texts `nac.*` in `api/notices/snap/v1.yaml` | What was found, by when to answer and what happens if not, in English and Spanish |
| The decision | `left_out_by_matches` in `app/services/nac_queries.py` | Leaves someone out of a month once a match about it is settled |
| The worker's screen | `frontend/src/pages/NacPage.tsx`, linked from the decision page | Query the NAC, see each match and its resolution, resolve it, and read and send the notice of match results |

## Queries (272.18(c)(2)-(3), (c)(6))

| Request | What it does |
|---|---|
| `GET /v1/snap/applications/{id}/nac` | Where the queries about everyone on the application stand: queried when, what still has to be verified first, and each match |
| `POST …/nac/query` | Queries the NAC about everyone who can be and hasn't been, and answers as the `GET` does |
| `POST …/nac/people/{person_id}/matches/{match_id}/resolution` | `{"resolution": "not_duplicate" \| "duplicate", "resolved_on": date}`: how a match was resolved. It is shared with the other State at once, and can be corrected |

All three need `evidence:record`, so workers and supervisors, never assisters. They take the
application's lock, like recording answers.

- **Who and when:** everyone on the application (the event `application`) and everyone who joined
  later ([snap-changes.md](snap-changes.md); the event `member_add`). Each is queried once per
  event. An application from a household still in its certification period on the day it applies
  is its recertification (273.14), so everyone on it is queried for the event `recertification`
  instead (`SnapDeterminationService.certified_until`, as for expedited service).
- **Only once verified:** the person's Social Security number, the household's residency (the
  applicant's home, as recorded) and the applicant's identity (the `identity` fact). Until then
  `waiting_for` lists `ssn`, `residency` and `identity`, and nobody is asked about. Someone
  without a legal name or date of birth can't be matched, so is not queried either.
- **What is sent:** the matching elements, name, Social Security number and date of birth (b)(3),
  and the person's id. It is recorded as a disclosure, and the number is revealed through
  `reveal_identifier`.
- **A match** is recorded in a `nac_query` fact from the source `nac`, unverified: the months the
  other State approved, whether it flagged the person vulnerable, and the other State's code. The
  code is never in a response, because the household must never learn where the match is
  ((c)(3)(iii)), and what a worker sees can end up in a notice.
- **Resolving starts at once:** the other State is told the day the match is found, well within
  the 10 days of (c)(3)(i).
- **The resolution** is the worker's finding from what they verified ((c)(3)(ii)); it is recorded
  from the source `caseworker` and shared with the other State the same day ((c)(3)(iv)). It can
  be neither before the query nor in the future. On its own it changes no decision (see below).
- **Without a NAC:** in production the synthetic NAC refuses, and the requests answer `503`
  `nac_unavailable`.

### How many queries

A query sends a person's Social Security number to the NAC and asks every other State's records,
so whoever can push applications through could use it to look people up. So a user may have the
NAC asked about at most `NAC_QUERY_LIMIT` people (50, the largest SNAP household) in any
`NAC_QUERY_WINDOW_MINUTES` (60) (decision of 2026-12-29; NIST AC-7, SI-10).

- **All of a query's, or none.** Everyone a query would ask about is counted before anything is
  sent, each audited as a search (fields `value:ssn` and `nac_query`). Past the limit nothing is
  sent or recorded, one refusal is audited, and the query is `429 too_many_queries`, with
  `Retry-After` saying when that many will fit, or without it when the query asks about more
  people than the limit itself.
- **What doesn't count:** reading where the queries stand, and anyone not asked about (already
  queried, still waiting, or without a legal name or date of birth).
- The count is `app/services/number_limit.py`, shared with SSN answers, Medicare numbers and
  online filings, each counted apart.

## The notice of match results (272.18(c)(3)(iii))

| Request | What it does |
|---|---|
| `GET …/nac/people/{person_id}/matches/{match_id}/notice?language=en\|es` | The notice, dated today until it is given and the day it was given after |
| `POST …/nac/people/{person_id}/matches/{match_id}/notice/given` | The household was given it today. Once only (`409 already_given`) |

- **It says:** what a national record shows (that the person may have received SNAP somewhere
  else in those months), that this changes nothing yet, what to do by the day to answer, and that
  without an answer the person may not get SNAP here for those months, after another notice and
  with the right to a fair hearing. Then whom to call. Samples are in
  `api/tests/fixtures/notices/nac-match-*.txt`.
- **It never says where:** not the other State, nor anything that points to it ((c)(3)(iii)).
- **The day to answer** is `snap.nac.days` (`respond_within`, 10) after the day it is given
  ((c)(3)(iii)(A): at least 10 days). Without a reviewed figure outside DEMO MODE the notice can't be
  written (`409 figures_not_reviewed`).
- **No written notice** for a match resolved as not a duplicate: a word to the household, noted in
  the case, is enough ((c)(3)(iii)(B); `409 no_notice_needed`).
- Reading it is recorded as a disclosure of the match and of the two names in it.

## The decision (272.18(c)(3)(ii); 273.3(a))

Someone takes no part in the household for a month a match is about (`SNAP-IN-ANOTHER-HOUSEHOLD`,
the reason for someone certified in another household, whose wording names no place) only once
all of this is so, as known when the decision is made:

1. a worker resolved the match as `duplicate`, from what they verified;
2. the household was given the notice of match results; and
3. the day to answer has passed.

Until then a match counts against nobody, and it never holds a decision up ((c)(3)(v)). If the
days to answer can't be read, nobody is left out. A worker who learns from the household's answer
that it is not a duplicate corrects the resolution, and the next decision counts the person again.

## The upload (272.18(b))

- **Who:** everyone with a SNAP eligibility segment on record now that overlaps the month of the
  upload. That is someone "approved to receive benefits for the benefit month in which the State
  agency is uploading the data" (b)(1). Segments come only from `DeterminationService.grant`, so
  nobody decided in DEMO MODE is ever sent.
- **What:** the legal name and date of birth on that day, the Social Security number, the State's
  id for the person, and the vulnerable individual flag (b)(3)-(4). The State's id is the person's
  internal UUID, never a government identifier.
- **Without a Social Security number:** the person is sent without one. 7 CFR 273.6 says how a
  number is obtained, and the NAC rule points to it (b)(4).
- **Without a name or date of birth:** the person is left out and counted, since the NAC could
  not match them. That only happens to a record that is incomplete.
- **The flag:** set only when the person said they are vulnerable or the State found it
  ((b)(4)(i), (c)(9)). Someone nobody has asked is not flagged, because the upload has to be
  accurate (b)(5). The reason, such as fleeing domestic violence or living in a shelter for
  battered women and children, is never asked for or stored.
- **How often:** once each working day (b)(2). The deployment's scheduler runs the command;
  this repository schedules nothing.

## Privacy

- Each Social Security number is decrypted through `reveal_identifier`, which records the reveal.
- Everything sent is recorded as a disclosure (`AuditLog.record_disclosure`), with the field names
  and never a value, under the purpose `program_integrity` and the system actor `nac-upload`. So
  each person's accounting of disclosures shows the upload.
- The command logs one event, `nac_upload_sent`, with how many were sent. It prints counts, but
  not how many are flagged vulnerable: in a small batch that could point at someone.
- NAC information may be used only to prevent duplicate participation (272.18(c)(8)).
