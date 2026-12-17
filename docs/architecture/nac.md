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

Not built yet: the query at application, recertification and when someone joins, what is done with
a match, and the notice of match results. They come in later parts of #37.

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
