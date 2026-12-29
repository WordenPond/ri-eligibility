# T-MSIS: the Eligible file (#50)

States report their Medicaid and CHIP enrollees to CMS every month in T-MSIS, the
Transformed Medicaid Statistical Information System. This system writes the **Eligible file**
(ELG) from what is on record:

- everyone with Medicaid (MAGI, EAD or LTSS) or a Medicare Savings Program;
- in the fixed-length format of the T-MSIS Data Guide, version 4.0.42 (data dictionary `v4.0.0`).

It only ever writes a **test file** (FILE-STATUS-INDICATOR `T`). It refuses to run in
production, and it refuses any Social Security number outside the synthetic range, as the NAC
does ([nac.md](nac.md)). Nothing is sent anywhere: it writes a file.

```
python -m app.tmsis eligible 2026-11 /tmp/eligible-2026-11.txt [SEQUENCE]
```

It prints and logs counts only. SEQUENCE is SEQUENCE-NUMBER: 1 for the month's first file, plus
one for each file after it.

## The layout comes from CMS's pages

`api/app/tmsis/layout.json` holds each segment's elements, read from the Data Guide's own pages by
`make tmsis-layout` (`scripts/tmsis_layout.py`) and never written by hand. For each element it
keeps:

- its size and fixed-length positions;
- its coding requirements;
- its valid values, with the dates each one is valid.

The pages fill their value tables in the browser, so the script reads them in Chromium (the
Playwright image `make browser-check` uses). When CMS publishes a new Data Guide version, run it
again and read the diff: a changed position or value is a change to what we send. Run it for one
segment with `python scripts/tmsis_layout.py api/app/tmsis/layout.json ELG00011`.

A list is read whole, past the page shown, through the page's own table. A list too long to keep
(the ZIP code list, about 43,000 entries) is kept as a count only (`value_list_entries`), and the
value's format is checked where it is written.

The county of each Rhode Island ZIP code comes from the Census Bureau's 2020 ZIP Code Tabulation
Area to county relationship file, read by `make tmsis-counties` (`scripts/tmsis_counties.py`)
into `api/app/tmsis/zip_county.json`: for each ZIP code area with land in Rhode Island, every
county it has land in. Three cross county lines (02816, 02831, 02861); their addresses are left
out, never guessed.

`app/tmsis/layout.py` writes a record:

- text fields (`X(n)`) are left-justified;
- numeric fields (`9(n)`) are right-justified with zeros;
- dates are CCYYMMDD, and an open end is `99991231`;
- a field left out is blank.

A value is refused, and nothing is written, when it:

- doesn't fit its field;
- contains a pipe or an asterisk;
- isn't on the element's list of valid values on the last day of the reporting period.

## What is written

A true full file refresh (FILE-SUBMISSION-METHOD `01`, SUBMISSION-TRANSACTION-TYPE `C`): every
segment on record, from its first day, in every file.

| Segment | What | Written |
|---|---|---|
| ELG00001 | File header | Once. TOT-REC-CNT counts every other record. |
| ELG00002 | Primary demographics: legal name, sex at birth, birth date, and the date of death on record (#52; one retracted as reported in error is gone) | Once a person, from their first reported day. |
| ELG00003 | Variable demographics: SSN, citizenship and status, household size, MBI, CHIP code, % FPL | Once a stretch (below). |
| ELG00005 | Eligibility determinants: case number, group, dual code, restricted benefits, level of care | Once a segment a stretch. |
| ELG00011 | State plan option: `06`, the Alternative Benefit Plan | For the adult group (72–75). The group's coding requirement asks for it. |
| ELG00012 | Waiver participation: the RI Comprehensive Demonstration, `11-W-00242/1`, type `01` | For every stretch of coverage. STC 4.1 puts every state plan population in the demonstration. |
| ELG00004 | Contact: address, county, telephone, living arrangement | For each home (`01`), temporary place (`03`) and mailing address (`06`) on record. |
| ELG00006–08 | Health home: the State plan amendment and health home, its provider, each chronic condition | For each `health_home` on record. |
| ELG00009 | Lock-in: the provider, its type, each service | For each `pharmacy_lock_in`. |
| ELG00010 | Money Follows the Person | For each `money_follows_the_person`. |
| ELG00013 | LTSS in a facility: level of care and the facility's number | For each stay in a nursing facility or ICF/IID under LTSS coverage. |
| ELG00014 | Managed care plan | For each `managed_care_enrollment`. |
| ELG00015–16 | Ethnicity, race | For everyone reported: each answer given, or "unspecified". |
| ELG00017 | Disability type | For each difficulty said or disability found. |
| ELG00018 | CMMI (1115A) model | For each `demonstration_1115a`. |
| ELG00020 | Home and community-based services target group | For each condition of each `hcbs_condition`. |
| ELG00021 | Enrollment time span: `1` Medicaid | For every stretch of coverage. |
| ELG00022 | Identifiers: an old MSIS number, reason `MERGE` | For each record merged into the one reported that had been reported before. |

Every segment of the Eligible file is written (CMS defines no ELG00019).

Segments are cut wherever something reported changes: another segment starts or ends, or
Medicare starts or ends. Records that are the same on both sides of a cut are joined again.

### Numbers

T-MSIS wants an MSIS-IDENTIFICATION-NUM of at most 20 characters and an MSIS-CASE-NUM of at most
12. Our ids are 36. So a person gets `RI` and ten digits (`msis_id`), and a case gets `C` and
eleven digits (`msis_case`). Each is assigned the first time it is reported and kept: both
tables are insert-only and scoped like the person or the case. The buy-in exchange sends the same
person number as its agency client ID (`app/services/msis_numbers.py`, [buy-in.md](buy-in.md)). SSN-INDICATOR is `0`, so an MSIS
number is never an SSN.

A case here is one person's ([case.md](case.md), ADR 0008), so so is a case number.

A record merged into another is reported under the kept record's number. The merged record's
old number is listed in ELG00022.

## Groups

`app/tmsis/coding.py` reads the decision that granted each segment and names its group in
CMS's terms. It decides nothing:

- it reads the decision's trace;
- for a MAGI child or pregnant person, it runs `magi.medicaid_or_chip` on the decision's own
  input, with the decision's own figures and dates.

| Our group | T-MSIS group | Restricted benefits | Source |
|---|---|---|---|
| MAGI `parent_caretaker_1931` | 01 | 1 | RI SPA 13-0018 S25, 42 CFR 435.110 |
| MAGI `pregnant`, at or below 190% FPL | 05 | 1 | SPA S28, 435.116 |
| MAGI `pregnant`, above 190% | left out | | Only the demonstration covers them (budget populations 6a, 6b): decision of 2026-12-23 |
| MAGI `child`, within the poverty levels (190% / 142% / 133%) | 07 | 1 | SPA S30, 435.118 |
| MAGI `child`, above them | 31, CHIP code 2 when CHIP-funded | 1 | 435.229, M-CHIP |
| MAGI `other_parent_caretaker`, `expansion_adult` | 73 at or below the 2009 standard for their population, else 72 | 7 | SPA S32, 435.119; RI SPA 13-0029 |
| MSP `qmb`, `slmb`, `qi`, `qdwi` | 23, 25, 26, 24 | 3 | SSA 1902(a)(10)(E) |
| EAD | 46 | 1 | SSA 1902(a)(10)(A)(ii)(X); 210-RICR-40-05-1 §1.6.2 |
| LTSS on SSI | 11 | 1 | 435.120 |
| LTSS by special income, in an institution | 42 | 1 | 435.236 |
| LTSS by special income, at home | 39 | 1 | 435.217; the waiver's 217-like group: decision of 2026-12-23 |
| LTSS by the medically needy spend-down | left out | | No reachable Rhode Island source says what benefits they get, 1 or 5: decision of 2026-12-23 |
| LTSS through the MAGI adult group | not again | | Reported on the MAGI segment |

**The adult group, 72 or 73.** CMS asks states to assign 72–75 "consistent with how they are
assigned for the purposes of state's reporting to the MBES". Rhode Island is not an expansion
state (42 CFR 433.204(b); SPA 13-0029). So someone is not newly eligible (73) when their income
is at or below the converted December 2009 standard for their population: 179% for parents and
caretakers, 102% for disabled adults. Anyone else is newly eligible (72), since nobody else had a
standard then. The standards are the dated figure `tmsis.not_newly_eligible_fpl_ratio`.

- Income is the decision's `percent_fpl`, before the 5% disregard.
- A disability counts if one is on record in the segment's first month.

**Restricted benefits 7** is the adult group's ABP, the section 1937 benchmark package. RI SPA
25-0019 makes the ABP the state plan's benefits. CMS's table of expected values lists 72–75 only
under 7.

**Level of care.** Highest or high is 003 (nursing facility), ICF/IID 004, long-term hospital
001; anyone not in LTSS is 888.

## Duals

Whoever has Medicare Part A or B on record in a stretch is a dual. Only the primary record carries
a dual code (DUAL-ELIGIBLE-CODE requirement 5); every other record of the stretch is `00` with
PRIMARY-ELIGIBILITY-GROUP-IND `0`.

- **MSP only:** the MSP group with dual code 01, 03, 06 or 05, restricted benefits 3.
- **QMB or SLMB with full Medicaid:** QMB Plus (02) or SLMB Plus (04). The record is in the MSP
  group with restricted benefits 1, as RESTRICTED-BENEFITS-CODE requirements 5 and 6 ask. The
  full-benefit group goes beside it.
- **Full Medicaid with Medicare, no MSP:** 08, on the full-benefit group.
- **QI or QDWI beside full Medicaid, or the adult group with Medicare:** the law doesn't allow
  either. Left out.

A dual's ELG00003 carries the Medicare Beneficiary Identifier, which T-MSIS requires. Someone on
Medicare with no MBI on record is left out until one is recorded (decision of 2026-12-23).

## Citizenship and status

Status is read on the first day of each stretch, or today if nothing was on record then.

| Status | CITIZENSHIP-IND / IMMIGRATION-STATUS |
|---|---|
| Citizen | 1 / 8, with CITIZENSHIP-VERIFICATION-FLAG |
| National | 2 / 8 |
| Eligible noncitizen (SSA 1903(v)(5)) | 0 / 4, from 2026-10-01. Before that, a qualified alien is 0 / 1. |
| Lawfully residing child or pregnant person, groups 05, 07, 31 (CHIPRA 214) | 0 / 2 |
| Anyone else, including undocumented children the State covers on its own | left out |

VETERAN-IND is required for a noncitizen:

- `0` when no military connection is on record;
- left out when there is one, since it may be a veteran's spouse or child, not the veteran
  (8 U.S.C. 1613(b)(2)).

SSN-VERIFICATION-FLAG is 1 only when SSA verified the number (`fdsh_ssa`, `ssa_sves`), 2 while it
waits, and 0 otherwise.

## Left out, and counted

Nothing that can't be reported correctly is sent; the run counts it by reason (`REASONS` in
`coding.py`). Some reasons leave out one segment, others the whole person.

**One segment:**

- `pregnant_demonstration`
- `medically_needy`
- `covered_by_magi`
- `funding_undecided`: the funding rule placed the person elsewhere, as when income data changed
  the group.
- `federal_tax_information`: FTI is not redisclosed (IRS Pub 1075).
- `household_size_unknown`
- `no_case`
- `msp_with_full_medicaid`

**One record about the person** (`app/tmsis/participation.py`):

- `no_county`: an address whose ZIP code isn't in one county, or isn't in Rhode Island's list.
- `home_outside_state`: a home outside Rhode Island (ELIGIBLE-ADDR-TYPE requirement 4).
- `no_phone`: a home address without a telephone number, which type `01` requires.
- `no_facility_number`: a stay in a facility with no NPI on record.

**The whole person:**

- `no_name_or_birth_date`
- `status_not_reportable`
- `veteran_unknown`
- `no_medicare_number`
- `adult_group_with_medicare`

Nobody left out is given an MSIS number, and nobody's numbers are revealed before they are known
to be reported.

## The Medicare number

`PUT /v1/people/{id}/medicare-number` (`evidence:record`) records a person's MBI. The body is
`{"number", "source"}`, where `source` is one of:

- `document`: the card or a letter from CMS or SSA was seen;
- `cms_mma`: the State's data exchange with CMS;
- `self_attested`: what the person said.

The first two verify it. The MBI is stored like an SSN: encrypted with a blind index, one owner,
through `PersonService` ([person-identity.md](person-identity.md)). It is never returned or
logged.

- The same number again changes nothing, and isn't counted: it is compared with that person's
  own record only.
- Another number replaces it, keeping the history.
- Someone else's number is a `409` (`medicare_number_in_use`).
- A number that isn't an MBI is a `422` (`medicare_number_invalid`).
- **How many numbers.** Any other number is compared with every record, and a refusal shows it is
  on someone's. So it is counted and audited as a search (fields `value:medicare_mbi` and
  `answer`) before it is compared, valid or not, on record or not. One user may give at most
  `MBI_ANSWER_LIMIT` (20) in any `MBI_ANSWER_WINDOW_MINUTES` (60); past that every number is a
  `429` (`too_many_numbers`, with `Retry-After`) and nothing is recorded. It is counted apart from
  Social Security numbers, the same way
  ([snap-answers.md](snap-answers.md#how-many-numbers); `app/services/number_limit.py`; NIST
  AC-7, SI-10). The same user recording two at once gets a `409` (`being_changed`) if the first
  takes too long.

It is recorded on the person's page ([case-view.md](case-view.md)), which says only whether one is on
record and proved.

## Privacy

Running it is audited under purpose `program_integrity`. Every row sent is recorded as disclosed:

- names, demographics, status, identifiers;
- MSIS numbers.

Every SSN and MBI read is a `REVEAL`. It logs one count (`added`) and prints counts only.

## Beyond eligibility

`app/tmsis/participation.py` writes what is on record about each person reported, with its own
dates (read from the first day the person is reported). The State's codes are spelled out in our
records and turned into CMS's codes there; a test checks every code against CMS's list for the
period.

**Contact (ELG00004).**

- **County:** from the address if on record, or else from its ZIP code (above).
- **Telephone:** the `phone` fact in force; required with a home address.
- **Living arrangement:** the residence's, in words.
- **Lines and city:** cut to the file's lengths (60 and 28 characters).

**LTSS in a facility (ELG00013),** for LTSS segments in a facility (on SSI, or by special income
in an institution).

- **Level of care:** a nursing facility is skilled care (`1`), because OBRA 87 made Medicaid's
  skilled and intermediate care facilities one kind, the nursing facility (Social Security Act
  1919(a); decision of 2026-12-23). An ICF/IID is intermediate care (`2`).
- **Facility number:** the facility's NPI, which the LTSS application's facility now takes
  (`share.facility.npi`).
- **Dates:** the stay and the coverage overlapping.
- **Not written:** care at home, which is no facility.

**Ethnicity and race (ELG00015, ELG00016).**

- **Source:** the `race_ethnicity` fact, in the categories of the HHS data standards under
  section 4302 of the Affordable Care Act.
- **Records:** one for each answer given, with the words for "another" origin or race.
- **Nothing said:** "unspecified" (ethnicity `6`, race `017`), from the first day reported
  (decision of 2026-12-23).
- **AMERICAN-INDIAN-ALASKA-NATIVE-INDICATOR:** whether the person is an Indian as 42 CFR 447.50
  defines it, if they said. It is not the race.

**Disability (ELG00017).**

- **Each difficulty said:** one record, from the six questions of the same standards
  (`functional_disability`).
- **A disability SSA or the State review team found:** blind is `02`; another disability is `07`
  ("other") when no difficulty was said.
- **`08` ("none"):** only when all six were answered no and nothing was found.
- **Nothing said or found:** no record.

**Enrollment the State runs outside eligibility.** Managed care, health homes, lock-in, Money
Follows the Person, CMMI models and HCBS target groups are each a fact a worker records (below),
reported as CMS's segment has them.

- **Lock-in:** CMS ended every type of service code on September 30, 2026. From then on a lock-in
  names no services, and only codes CMS still lists on the period's last day are written.
- **Money Follows the Person:** says why it ended, and only once it has (MFP-REASON-PARTICIPATION-ENDED requirement 4).

## Situational

`app/tmsis/situational.py` fills an element CMS asks for "when the State has it" only from what is
on record; otherwise it is blank.

| Element | From |
|---|---|
| APPLICATION-SIGNATURE-DATE | The date of the application the decision was made on |
| INCOME-CODE | The decision's percentage of the poverty guideline, in CMS's bands |
| MARITAL-STATUS | A spouse (`19`) or domestic partner (`24`) on record in the stretch. Nothing is said of anyone else, who may never have married or be widowed. |
| IMMIGRATION-STATUS-FIVE-YEAR-BAR-END-DATE | For a status that waits (8 U.S.C. 1613(a)) and isn't spared (1613(b)): five years (`magi.immigration.waiting_months`) from when it was granted |
| ELIGIBILITY-REDETERMINATION-DATE | The case's renewal due date, when after the record's first day |
| CONTINUOUS-ELIGIBILITY-CODE | `001` for children (groups 07, 31) from January 1, 2024. 1902(e)(12), as amended by the Consolidated Appropriations Act, 2023, section 5112, made it required. |
| TANF-CASH-CODE | `2` when RI Works (TANF) income is on record in the stretch |
| ELIGIBILITY-TERMINATION-REASON | The first reason of the decision that ended the segment, mapped in `TERMINATION` |

What is recorded from the filing day (a spouse, TANF income) is read over the stretch, as
Medicare and disability are.

**Termination reasons.** The mapping (`TERMINATION`) uses these codes:

- income over the limit is `01`;
- resources are `02`;
- death is `06`;
- a renewal not answered is `13`;
- community engagement not shown is `25`;
- no longer in a group is `26`;
- no level of care is `09`;
- income not verified is `32`;
- status, or status not proved, is `33`;
- resources not verified are `36`;
- a transfer penalty is `22`, with its words.

Reasons that decide a month without ending coverage are listed in `NOT_AN_END`: a month before
the application, or QI closed to newcomers. A test keeps every Medicaid reason in one list or
the other. CMS's requirement 4 holds: nothing is said while the segment ends after the reporting
period.

**Left blank.**

- SSDI-IND: Social Security income doesn't say whether it is disability.
- ENGL-PROF-CODE: not asked.
- PREFERRED-LANGUAGE-CODE: CMS doesn't publish its list in the Data Guide.
- ELIGIBILITY-EXTENSION-CODE, SSI-STATE-SUPPLEMENT-STATUS-CODE and CONCEPTION-TO-BIRTH-IND: what they
  report isn't recorded. Rhode Island pays an SSI state supplement, but this system doesn't record
  receiving it.

## What a worker records

All with `evidence:record`; lists with `person:read`, recorded as disclosures.

**Facts: `/v1/people/{id}/facts/{code}`.** POST records one, GET lists them, and
`POST …/{lineage_id}/end` ends one. The codes are registered fact types in
`app/facts/enrollment.py`:

| Code | Holds |
|---|---|
| `phone` | A ten-digit number and its kind |
| `race_ethnicity` | Ethnicity and race (section 4302), voluntary |
| `functional_disability` | The six disability questions, voluntary |
| `managed_care_enrollment` | The plan's number and kind (42 CFR 438.2) |
| `health_home` | The SPA, the health home, its provider number, the chronic conditions (SSA 1945) |
| `pharmacy_lock_in` | The provider, its CMS type, the services (42 CFR 431.54(e)) |
| `money_follows_the_person` | Where from, where to, with family; why it ended, given with the end |
| `demonstration_1115a` | The CMMI model's name |
| `hcbs_condition` | The target groups (SSA 1915(c), (i), (j), (k)) |

- **Replacing:** a new race and ethnicity or disability answer replaces the one in force from its
  day.
- **CMS codes:** a lock-in's codes are checked against CMS's lists for its first day.
- **Refusals:** a `422` gives each reason (`invalid`, `not_a_cms_code`, `dates_out_of_order`,
  `ends_with_its_end`, `why_it_ended`), never the value.

**Residences: `/v1/people/{id}/residences`.** POST records a home, temporary place or mailing
address from a day, ending the one of that kind before it; GET lists them.

- **Without an address:** only a homeless home may leave it out (`422 address_invalid`).
- **Overlap:** one already recorded from a later day is a `409` (`residence_conflict`).

**On the application.** The one application asks each person for a telephone number and the
section 4302 questions, all optional (`phone`, `race_ethnicity`, `disability_questions` on
`OnePersonIn`). A question left unanswered records nothing, never a "no".
