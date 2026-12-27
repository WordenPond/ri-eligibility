# Dual eligible status and the MMA file

Issue #52. Code: `api/app/services/dual_status.py`, `api/app/services/mma.py` and the command
`api/app/mma.py`. Tests: `api/tests/test_mma.py`. The sources are in
[research 02 §6.4-6.5](../research/02-federal-medicaid-medicare.md).

The law in brief:
- Every State sends CMS a file "identifying each full-benefit dual eligible individual enrolled in
  the State for each month", with "a dual eligible type code" and "institutional status", at least
  monthly and, from April 1, 2022, with updates every business day (42 CFR 423.910(d)(1),
  (d)(2)(ii); 85 FR 25510, 25572-25574). The file is due by the last day of the month.
- CMS asks for partial duals too (QMB, SLMB, QI and QDWI only), and uses the file to enroll full
  duals in Part D, deem duals for Extra Help, and count the State's phased-down contribution
  ("clawback") (MAPD State User Guide v13.0, 11/19/2025, §4).
- "Daily means every business day", and a day with nothing to send needs no file (§4.1; 85 FR
  25572).

This repository connects to no CMS system, and can't: the only client is `SyntheticCms`, like the
NAC's ([nac.md](nac.md)).

## Dual status

`dual_status(msp_group, full_medicaid, medicare)` gives CMS's code for one month. The codes and
their split between full and partial benefit are the guide's §5.7 and the MMCO's "Technical
Instructions to Utilize CMS Data on Dually Enrolled Beneficiaries" (10/03/2024):

| On record in the month | Code | Benefit |
|---|---|---|
| QMB | 01 QMB only | partial |
| QMB and full Medicaid | 02 QMB plus | full |
| SLMB | 03 SLMB only | partial |
| SLMB and full Medicaid | 04 SLMB plus | full |
| QDWI | 05 | partial |
| QI | 06 | partial |
| Full Medicaid, no QMB or SLMB | 08 other full-benefit dual | full |

- **Read, never stored:** from the segments on record. An MSP segment's group, and any segment of
  full Medicaid: EAD or LTSS (`non_magi_medicaid`), and every MAGI group. Rhode Island's CHIP is
  an expansion of Medicaid, so a CHIP-funded child has full Medicaid (T-MSIS code 10 is for a
  separate CHIP only). Two MSP groups in one month: the better one counts (`ssi_eligibility.rank`).
- **Death:** nobody is dual after the month they died in. The fact type `death` records the death ([death.md](death.md)).
- **Medicare:** nobody is dual without Part A or Part B entitlement on record in the month. "Full
  benefit dual eligible individual" is someone with Medicaid who has Part A or B (42 CFR 423.772).
- **QI or QDWI with full Medicaid:** the law excludes it (SSA 1902(a)(10)(E)(iv), 1905(s)(4)), so
  the record should never hold both. If it does, `08` is sent, which favors the person: CMS deems
  them for full Extra Help.
- **Never sent:** 09, 10, 99 and 00. "Dual status codes 09/99 (unknown) are not valid codes to
  submit on the MMA Request file" (§5.7).
- **Institutional status** (Table 7-3 item 17): `Y` when an LTSS segment for a nursing facility,
  ICF/IID or long-term hospital covers the whole month; `H` when one for home and community-based
  services does; otherwise `N`. The setting is the one the LTSS decision was made on (its input).
  Only full duals can be `Y` or `H` (§6.3; 42 CFR 423.772; SSA 1902(q)(1)(B)): it gives them $0
  Part D copays.
- **Merged records** count as the surviving person, with every merged record's segments and
  Medicare.
- **As known when:** `DualStatuses.timeline` loads every recorded version, so the status of any
  month can be read as on record at any time. The daily file uses this.

The MMA file reads the status here, and the buy-in exchange ([buy-in.md](buy-in.md)) the same
timeline. T-MSIS
(#50, [tmsis.md](tmsis.md)) codes the same segments itself, by stretches of days with one record
a group (`app/tmsis/eligible.py`). The codes agree (research 02 §6.5) except where the law gives
no answer: a QI or QDWI beside full Medicaid is 08 here, the reading that favors the person (they
have full Medicaid, so Part D deems them), and left out of T-MSIS (`msp_with_full_medicaid`). A
change to either coding needs the same in the other. Both stop after a confirmed death, since the
segments end there ([death.md](death.md)).

## The files

```
python -m app.mma monthly [YYYY-MM-DD]
python -m app.mma daily SINCE [YYYY-MM-DD]
```

- **monthly:** a current-month `DET` record for everyone dual in the month of the day (today in
  Rhode Island by default), as on record now. Send it once a month: it is the "comprehensive
  file … including all known dually eligible beneficiaries" (§4.1, §5.1).
- **daily:** for each month from the current one back 36, every person whose status that month is
  not what was on record at `SINCE` gets a record. That is a `Y` record with the status now, or,
  for someone no longer dual that month, an `N` record with the old code. A record for a past
  month is a retroactive record, and repeats every field (§5.2). `SINCE` is the time the last file
  was made, an ISO 8601 date and time with its offset. The deployment's scheduler keeps it, and
  nothing here stores it. Sending a change twice does no harm, since CMS keeps the last record for
  a month (§4.3).
- **36 months:** "CMS can automatically process records up to 36 months of retroactivity from the
  current reporting month". Earlier months need the MMCO's approval in advance, so they are not
  sent (§5.2, p. 85).
- **Who changed:** anyone with a segment, Medicare Part A or B, or a death recorded or closed
  after `SINCE`. A change of name or number alone isn't a change of status, and is not sent.
- **When:** the deployment's scheduler runs it. This repository schedules nothing.
- **What it prints and logs:** the counts of records, of `N` records and of people left out. It
  logs one event, `mma_file_sent`, with the count (`added`). It runs as the system actor
  `mma-file`, for eligibility determination.

### The layout (§7, Tables 7-2 to 7-4)

Every record is 180 bytes: a header (`MMA`, `RI`, the month and year the file is made), a `DET`
record for each person and month, and a trailer (`TRL`, the count in 8 digits, `RI`, the same
month and year). "The header date must match the file date."

| Item | Positions | What is sent |
|---|---|---|
| 1 Record ID | 1-3 | `DET` |
| 2 Eligibility month/year | 4-9 | `MMCCYY` of the month the record is about |
| 3 Eligibility status | 10 | `Y`, or `N` for a month someone is no longer dual |
| 4-5 Beneficiary identifier, type | 11-26 | The MBI and `M`, or blanks without one |
| 6 SSN | 27-35 | The number, or nine 9s without one. The guide's edits treat 9-filled as no number (§5.4) |
| 7 State Medicaid ID | 36-55 | Blank. CMS doesn't use it, and the person's internal id never leaves |
| 8-11 Names | 56-106 | The legal name on that day, plain ASCII (accents dropped), cut to 12, 20, 15 and 4 |
| 12 Gender | 107 | `M`, `F` or `U`, from sex at birth |
| 13 Date of birth | 108-115 | `MMDDCCYY` |
| 14 Dual status code | 116-117 | As above |
| 15 FPL indicator | 118 | `9`, unknown. "Do not derive this value from the Dual Status Code". Income as a percentage of the poverty level depends on the method and the group, and no decision stores one figure for it |
| 16 Drug coverage | 119 | `9`, always (not used) |
| 17 Institutional status | 120 | As above |
| 18-29 LIS items | 121-157 | Blank. They are for `LIS` records, and the State decides no Extra Help applications |
| 30 Filler | 158-180 | Blank |

**Left out, and counted:** someone with neither an SSN nor an MBI ("rejected if there is neither an
SSN nor an identifier"), or without a legal name or date of birth, which CMS matches on (§6.1.1).
Only an incomplete record has none of these.

**Not built:**
- **`PRO` (prospective) records** for people with full Medicaid who are not yet on Medicare (§§5.3-5.6): someone 64 years and 7 months or older, or with a disability likely to lead to Medicare. The second needs a finding that nothing on record makes. CMS counts them neither for the clawback nor for the match rate.
- **`LIS` records,** because the State decides no Extra Help applications.
- **Future months.**
- **Reading CMS's response file** (§8).

## Privacy

- Each number is decrypted through `reveal_identifier`, which records the reveal.
- What is sent is recorded as a disclosure (`AuditLog.record_disclosure`). The rows are the name,
  demographics, identifiers, segments and Medicare entitlement. Only field names are recorded,
  never a value. So each person's accounting of disclosures shows the file.
- Nothing about a person is printed or logged. The counts are not broken down by status, because
  in a small file that could point at someone.
- `SyntheticCms` refuses to run in production, and refuses any record without a synthetic Social
  Security number. An MBI alone can't be told apart from a real one, so every record it takes
  must carry a synthetic SSN.
