# Extra Help leads: SSA's data as Medicare Savings Program applications

Issue #215. Code: `api/app/schemas/lis_lead.py`, `api/app/services/lis_leads.py`, the command
`api/app/lis_leads.py`, and in the rule `msp.application` the input
`income_and_resources_reported`. Tests: `api/tests/test_lis_leads.py` and the last case of
`api/golden/msp/application.yaml`. The sources are in
[research 02 §6.2.1](../research/02-federal-medicaid-medicare.md).

The law in brief:
- SSA sends the State the data of every Part D Extra Help (Low-Income Subsidy) application it
  decides, and the State must treat it as an application for the Medicare Savings Programs
  (Social Security Act 1935(a)(4), 1144(c); 210-RICR-40-05-1 §1.7.3(A)(2)).
- It is filed on the Extra Help application's date (CMS SMDL #10-003).
- Someone who objects, by ticking "No, do not send the information to the State" on the SSA-1020
  (question 15), is never sent. A lead therefore always means "didn't object".

## Taking in a day's file

```
python -m app.lis_leads take-in FILE [YYYY-MM-DD]
```

- **When:** SSA sends the data every working day, as a file to the State (SMDL #10-003). The
  deployment's scheduler runs this once for each file. This repository schedules nothing.
- **The date:** the day the State received the file, today by default. It becomes the MSP
  application's `application_date`.
- **What it does:** each line is one lead, recorded as an MSP application. A line that can't be
  taken in is printed by number with the reason's code. The other lines are still taken in, and
  the command then exits with 1.
- **What it prints and logs:** counts, line numbers and codes, never anything about a person. It
  runs as the system actor `lis-leads`, for eligibility determination, so every write is in the
  audit log.

### The format: one JSON object a line

`LisLead` uses SSA's fields under readable names. The meanings, periods and codes come from CMS
SMDL #10-003 Appendix A (2010), checked against SSA's "LIS Data For MSP" (2025).

**Why JSON, and not SSA's fixed-width record:** that record's byte positions, number encoding
and character set are only in the State's agreement with SSA. The 2010 layout prints `S9(06)V99`
in 5 bytes, which suggests packed decimal, but doesn't say so. The 2025 layout has no positions at
all. So the State's file transfer, which knows the agreement, writes this format, and nothing
here guesses at bytes. This follows the NAC, which also has no client for the real service
([nac.md](nac.md)).

| Field | SSA's field | How it is used |
|---|---|---|
| `applicant`, `spouse`: `ssn`, `given_name`, `middle_name`, `family_name`, `suffix`, `birth_date` | COSSN, names, date of birth (`MMDDCCYY`) | A new person for each, with SSA as the source; the spouse lives with the applicant and doesn't apply |
| `application_date` | Application Date (489-496) | `extra_help_filed_on`: the date the MSP application counts as filed |
| `subsidy_approved`, `decided_on`, `denial_reasons` (`NAB`, `FTC`, `RES`, `INC`) | Subsidy Approved, Approval/Disapproval Date, denial codes | `NAB` ("does not or will not have Medicare") is recorded as no Part A; `FTC` means no figures (below). `decided_on` tells one decision of SSA's from another |
| `stopped_at_question_3` | Check "YES" on Question 3 (497) | No figures (below) |
| `bank_accounts`, `investments`, `cash`, `real_estate` | Resources (498-517) | The applicant's resources, before any exclusion |
| `social_security`, `railroad_retirement`, `veterans_benefits`, `pensions_and_annuities`, `other_unearned` | Income Not from Work (520-544), "full monthly amount" | The applicant's monthly income |
| `wages`, `spouse_wages`, `self_employment`, `spouse_self_employment` | Earned Income (545-564), "annual" | Each person's yearly income, spread over twelve months |
| `self_employment_loss`, `spouse_self_employment_loss` | Net Loss from self-employment (565-574) | Taken, not used (below) |

**Not taken**, and refused if present:
- the address and phone;
- the Medicare claim number (HICN);
- sex;
- the burial answer;
- SSA's own subsidy figures (resource level, income used, % of poverty, premium subsidy).

Nothing decides on these, so nothing about a person is stored for them. Without the burial answer
the decision can't exclude burial funds, so the worker asks about them.

A lead that contradicts itself is refused. Examples:
- decided before it was filed;
- a denial without reasons, or reasons for an approval;
- a spouse's income with no spouse;
- both people with the same number.

## How a lead is recorded

`LisLeadService.take_in(lead, received_on)` records one lead in a savepoint. The facts are written
as the MSP application form writes them ([msp-application.md](msp-application.md)), and
`MspApplicationService` reads and decides it unchanged. Its `GET`, `/determinations`,
`/determine`, the worker's screens and the task queue all apply to it.

- **Source:** every fact has the source `ssa_lis_lead` and is `verified`. "States are not
  required to separately verify income and resources that are reported by SSA" (SMDL #10-003),
  and what is obtained elsewhere is not asked for again (42 CFR 435.952(c); CIB 2021-11-01).
- **Valid from** the Extra Help application date, reported on the day received.
- **Answers** (`msp_answers` version 2):
  - the applicant applies, filed Extra Help on its date, didn't object;
  - with `NAB`, has no Part A;
  - with no figures, `figures_not_reported`;
  - the spouse doesn't apply.
- **Whose income:** unearned income and resources are of "applicant and spouse (if living
  together)" together, so they are the applicant's: CMS Pub. 100-24 ch. 1 §1.6.2.3 deems them to
  the applicant. Wages and self-employment are each person's.
- **Amounts of zero are left out:** with the figures reported, they are SSA's answer of none.

### Not recorded twice

The submission key is a UUIDv5 of three things:
- the applicant's blind index (never the number);
- the Extra Help application date;
- SSA's decision date.

The same lead sent again returns the application already recorded. If the same key comes with
other figures, it is refused as `lead_changed`.

When SSA decides the same Extra Help application again, the new decision date gives a new
application filed on the same date. Each decision only ever gives more
([msp-application.md](msp-application.md#eligibility)), so a second one does no harm.

The content hash replaces the numbers by their blind indexes, so it holds nothing an SSN could be
guessed from.

### People and their numbers

As with every application, the people on a lead are new records. Matching people is the master
person index's job, and isn't built yet ([person-identity.md](person-identity.md)).

The number is searched for first, by blind index, and that search is audited.
- **Nobody has it:** it is recorded on the new person.
- **Someone has it:** the new record goes without it. The command counts these, and a worker
  settles it by merging the records, as with a SNAP number on record for someone else
  ([snap-answers.md](snap-answers.md)).

## Deciding it

The decision runs `msp.application` like any other application (`POST
/v1/msp/applications/{id}/determine`). The Extra Help date counts as the filing date, so QMB
starts the month after it (`msp.coverage_month`).

**What a lead never says is open, and the decision asks for it:**
- **Part A:** Extra Help needs Part A *or* Part B, and QMB, SLMB and QI need Part A. Without
  Part A on record, the decision is `unknown` with `part_a` missing.
- **Income and resources, when the lead has none:** the person stopped at question 3 (resources
  over the Extra Help limit), or SSA denied it for failure to cooperate (`FTC`). Then nothing is
  recorded, the answers say `figures_not_reported`, and `msp.application` is `unknown` with
  `income_and_resources_reported` missing. It is never decided on none. CMS requires every lead to
  be adjudicated, the missing information to be asked for, and at least 30 days to answer
  (SMDL #10-003; Pub. 100-24 §1.6.2.3).
- Citizenship or immigration status and disability, as for the form.

There is no way yet to add an answer to an MSP application after it is filed: not for the form's,
and not for a lead's. Until there is, a worker who gets the missing answers records them on a new
application with `extra_help_filed_on` set to the lead's date, which keeps the filing date.

## Interpretations to confirm

| Question | What the system does | Sources |
|---|---|---|
| Whose are the joint unearned income and resources? | The applicant's | CMS Pub. 100-24 ch. 1 §1.6.2.3 (Transmittal 7, 2025-01-16, which rests on the suspended 42 CFR 435.911(e)); SSA's 2025 field list ("of LIS applicant and spouse (if living together)") |
| What period are wages and self-employment for? | A year, spread over twelve months | SMDL #10-003 Appendix A ("annual", "for the year"); the 2025 list gives no period |
| Railroad retirement | A pension: unearned income | 20 CFR 416.1121(a) |
| "Other" income | Asked about, as for the form: whether it is based on need decides how it counts | 20 CFR 416.1121, 416.1124 |
| A self-employment loss | Not taken off other income. A month's income is never below zero, as for the form | 20 CFR 416.1111(b) would let it offset; the State should confirm |
| `NAB` | No Part A | SMDL #10-003 ("does not or will not have Medicare during the life of the application") |
