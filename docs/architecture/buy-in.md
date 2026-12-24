# The State buy-in exchange

Issue #52. Code: `api/app/services/buy_in.py` and the command `api/app/buy_in.py`. Tests:
`api/tests/test_buy_in.py`. The sources are CMS Pub. 100-24, the Manual for State Payment of
Medicare Premiums: ch. 1 (Rev. 7, 2025), ch. 2 (Rev. 4, 2020), ch. 3 and ch. 4 (Rev. 4), and
research 02 §6.4.

A State with a buy-in agreement pays the Medicare premiums of the people in its coverage group,
and tells CMS who they are every business day (42 CFR 406.26(a)(1)(i), 407.40(c)(4); daily since
April 1, 2022, 85 FR 25513). CMS answers with replies and a monthly bill. This repository sends
only to `SyntheticCms`, which takes synthetic Social Security numbers only and refuses to run in
production, as for the MMA file ([mma.md](mma.md)). Nothing comes back from it, so no reply or
bill is read.

## Who is in it

Rhode Island is a Part A buy-in State, and its Part B coverage group is cash assistance and the
Medicare Savings Programs (ch. 1 Appendix 1.D):

| Agency code | Who, in a month | BIEC |
|---|---|---|
| `410` Part B | QMB, SLMB or QI, with Medicare Part A or B | `P`, `L`, `U` |
| `S41` Part A | QMB whose Part A is not premium-free | none (ch. 2 §2.7.3.2) |

- **SSI recipients** are accreted by CMS itself (`1180`); the State sends nothing for them.
- **Full Medicaid without an MSP** (`M`) is not in Rhode Island's group.
- **QDWI** has no BIEC and no buy-in: the State pays its Part A premium outside the exchange (ch. 2
  §2.5.2).
- **Nobody after the month they died in.** Both read the timeline dual status reads
  (`Timeline.msp_group`, `Timeline.medicare_in`), so the buy-in, the MMA file and the death fact
  always agree ([death.md](death.md)).

## What is sent

`python -m app.buy_in daily SINCE`, `SINCE` being the time of the last exchange. For everyone whose
segments, Medicare or death changed on record since then (or within the 14 days before, for a
99 that falls due), each month from 36 back (the most a State pays for, 42 CFR 407.47(f)(1)) to
next month is compared, as on record at `SINCE` and now. What CMS was told is what was on record at
`SINCE`, so nothing is stored.

| On record | Sent | Dated |
|---|---|---|
| Coverage CMS wasn't told of that goes on | `61` accretion | its first month (ch. 2 §2.5.1.2) |
| The same, starting earlier on a record still open | `61` | the new first month (§2.7.1.1) |
| Coverage wholly in the past | `75` closed period | first and last months (ch. 3 §3.3.2 item 13) |
| Coverage that stops | `51` deletion | the last month covered (ch. 4 code 50; ch. 2 §2.6.1.3) |
| Coverage that stops at a death | `53` | the month of death (ch. 4 p. 37) |
| Months taken away from coverage that goes on | `51`, then `61` | the last month before, the first after |
| Another MSP group on an open Part B record | `99` | blank: from now on (ch. 2 §2.5.3.1) |

- **How far back a deletion goes.** Part A coverage ends with the month CMS receives the notice
  (42 CFR 406.26(c)(2)), so a Part A `51` is never dated before the current month. Part B goes
  back to the second month before (407.48(c)). A death goes back to its month (ch. 2 §2.7.1.2).
  When the bound leaves nothing to take away, nothing is sent.
- **A closed period is never shortened.** CMS takes no deletion on a record that isn't open (20XX).
- **A past change of group** can't be sent: a `99` applies only from now on (§2.5.3.1).
- **Part B before Part A.** Each agency has its own file, Part B first (CMS takes a Part A
  accretion only once Part B buy-in is open, §2.5.3.2). A day with nothing to send needs no file
  (85 FR 25571).

### The BIEC

CMS rejects a Part B accretion that carries `P`, `L` or `U` (21XX sub-code C), so the accretion
goes out with the BIEC blank and a `99` adds it afterwards (ch. 2 §2.5.3.1). CMS's tip sheet of
2020-09-28 says "after 5-7 business days". The `99` is due 7 weekdays after the coverage's first
month came to be on record, which is 5 business days even with two holidays among them. A record
whose `99` went out gets another when its group changes; one still waiting for its first gets
nothing more, since that one will carry the group as it is then.

That timing assumes the daily exchange the law requires: a `99` goes out in the run whose `SINCE`
is before its due time and whose run time is at or after it. `python -m app.buy_in biec` sends a
`99` with the current group for every Part B record open now. Run it once 5 to 7 business days
after the first exchange (whose accretions are all older than 7 weekdays), and again 3 business
days after a `99` was rejected, as the tip sheet says.

## The file

Ch. 3 §3.3, 120 positions a record, one file per agency:

- **Header:** `TEST` (only the synthetic CMS exists), the creation date, the agency code, `H`.
- **Detail:**
  - 1-12: the Medicare number, the MBI, which CMS accepts;
  - 13-36: the surname, with a suffix after a space ("FOX JR");
  - 37-51: the given name;
  - 52: the middle initial;
  - 53: the sex;
  - 54-61: the date of birth, CCYYMMDD;
  - 62-70: the SSN, or blank;
  - 71-72: the BIEC, Part B only;
  - 73-75: the agency code;
  - 76-77: the transaction code;
  - 83-88: the effective month, blank for a `99`;
  - 89-94: a `75`'s last month;
  - 101-120: the agency client ID.
  
  Names are in upper case, without periods; apostrophes and hyphens stay.
- **Trailer:** the agency code, `T`, the bill month (two months on, §3.3.3) and a 7-digit count.

The agency client ID is the person's MSIS number (`app/services/msis_numbers.py`), shared with
T-MSIS ([tmsis.md](tmsis.md)): 12 characters, given the first time either file names someone and
never changed. CMS matches an accretion on the Medicare number, surname, given name and date of
birth (§3.4.1), so someone without a Medicare number, legal name or date of birth on record is left
out and counted. A worker records the number at `PUT /v1/people/{id}/medicare-number`.

Everything sent is recorded as a disclosure: names, birth, identifiers, the MSIS number, segments
and Medicare records. The command prints and logs counts by agency and transaction code, never
anything about a person.
