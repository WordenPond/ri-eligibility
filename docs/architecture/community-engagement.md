# Community engagement: the work requirement of the adult group (#46)

From January 1, 2027, someone in Medicaid's adult group (19 to 64, 42 CFR 435.119) has to show
community engagement, or be excluded from it, to be eligible: Social Security Act 1902(xx), added
by P.L. 119-21 section 71119, and 42 CFR 435.550 to 435.560 (CMS-2454-IFC, 91 FR 33348, June 3,
2026). Rhode Island's design is on staycovered.ri.gov (updated 10/19/2026); the research is in
[02-federal-medicaid-medicare.md](../research/02-federal-medicaid-medicare.md) §5.1 and
[01-ri-medicaid-medicare.md](../research/01-ri-medicaid-medicare.md) §7.4.

Nobody else is asked. Children, pregnant people and people with Medicare are in other groups, and
so are most parents and caretaker relatives of a dependent child (Rhode Island's design names
them as not subject to it); one who is in the adult group is excluded anyway while the child is 13
or under.

## The rules

| Rule | What it decides |
|---|---|
| `magi.community_engagement` | Excluded, shown, deemed shown, or not shown for the months assessed (435.551 to 435.556). Version 2 also says whether it was not met or not answered |
| `magi.community_engagement_noncompliance` | What follows when it was not shown (435.558): held harmless; a notice of noncompliance; 30 days to answer it; then a denial or an end, for one of the [reasons](#not-met-or-not-answered) below |
| `magi.application` version 2 | Version 1 with both, for someone placed in the adult group; from benefit month 2027-01 (435.559(a)) |

**A month is shown** with 80 hours of work, community service or a work program, or of them
together with school taken less than half time (credit hours × 3 × 4.33 weeks, or hours in class
without credit hours); with school at least half time; with income of at least the federal minimum
wage × 80 ($580); or, for a seasonal worker, with that on average over the six months before
(435.552). Hours of work not on record are the month's income ÷ the minimum wage (435.552(e)(2),
a State option taken because it only adds hours). Income is the person's own MAGI-based income
(435.552(f)(2)): what MAGI leaves out doesn't count.

**A month is deemed shown** if, for any part of it, the person was under 19, had Medicare or was
excluded; if they were an inmate in the three months ending on its first day (435.553); or if they
had a short-term hardship Rhode Island offers: an inpatient stay, a declared disaster, travel for
serious medical care. Rhode Island says high unemployment "currently does not apply" (435.555,
`magi.community_engagement.hardship_events`).

**Excluded** (435.554(c)): former foster youth; American Indians and Alaska Natives; parents,
guardians, caretaker relatives and family caregivers of a child 13 or under or of a disabled
person; veterans with a disability rated as total; the medically frail; people complying with RI
Works work rules, or in a SNAP household and not exempt from its work requirement; people in drug or
alcohol treatment; inmates; people who are postpartum. Since *Massachusetts v. Oz* (D. Mass.,
October 29, 2026) a medically frail person need not also show their condition keeps them from
complying.

**Which months** (435.556): applying, the month before the month of application (Rhode Island's 1
of the 1 to 3 the regulation allows); at renewal, any one month of the period that stood; joining
the adult group from another MAGI group during a period, the months of it so far. Someone already
in the adult group is not assessed again until renewal (435.559(c)).

**Not shown** (435.558): the decision asks, and its notice is the notice of noncompliance. The
person has 30 days from receiving it, taken to be five days after it was given; a later notice
about the same months doesn't restart them. Meanwhile an application waits (`unknown`, nothing
granted) and coverage someone has continues (the renewal passes, `community_engagement_asked`).
Decided after the days with nothing shown, the application is denied, or the renewal fails and the
coverage ends as any MAGI termination does, once its notice of adverse action is given in time
([medicaid-notice.md](medicaid-notice.md)).

### Not met, or not answered

CMS asks for the two separately (Eligibility Processing metrics 12 and 13, Performance Indicators
10m and 10n; 42 CFR 435.562(d)), so from benefit month July 2027 version 2 of both rules gives one
of two reasons (#364):

| Code | When | In reports |
|---|---|---|
| `MAGI-CE-NOT-MET` | What is on record settles it: every month assessed has an answer or was shown, not enough of them were shown, and nothing waits for proof | Established: they don't qualify |
| `MAGI-CE-NOT-ANSWERED` | Anything else | Procedural: what was needed never came |
| `MAGI-CE-NOT-SHOWN` | A month before July 2027 (version 1): either | Procedural; the lines that need to know are blank |

- **An answer in part is not answered**: one month of six at renewal, school less than half time
  without its hours, or, from 2028, hours still to be proved (decision of 2026-12-23).
- **An answer counts whenever it was given**, before the notice too: 20 hours said on the
  application and nothing after the notice is not met (decision of 2026-12-23).
- **An answer** is what is recorded for the month as `community_engagement`: hours, school or a
  hardship, any one of them. Income and hourly pay from other records are no answer of theirs.
- **Why July 2027**: nobody can be denied for it on an application or renewal for an earlier
  month, because they are held harmless. Only a change to an earlier month, decided after June
  2027, still gets `MAGI-CE-NOT-SHOWN`. Decisions stored before version 2 replay as they were.

**Held harmless** (CMS SMD #26-006): for an application received, a renewal begun (60 days before
it is due, `magi.renewal.notice_days`) or a change decided through June 30, 2027, it is assessed
and the result given, but nothing is decided against anyone for it. Rhode Island opted in on
December 10, 2026, and asked CMS to start on April 1, 2027; neither was approved when this was
written. The rule starts January 1, 2027 with everyone held harmless to June 30, 2027: the reading
that favors the applicant whichever way CMS decides.

**What a person only says** counts through December 31, 2027 (435.557(b)(2)(i), accepting other
information as 435.952(c) allows). From January 1, 2028 documentation is required whenever it is
reasonably available (435.557(b)(2)(ii)): hours, school and hardships said but not documented
leave the month waiting for proof, and so not shown, which brings the notice of noncompliance and
its days to send it (`magi.community_engagement.attestation_accepted_through`).

What each decision concluded is at the top of its determination: `community_engagement`
(`excluded`, `shown`, `not_assessed`, `not_shown`, `held_harmless`), `community_engagement_assessment`
(`application`, `renewal`, `change`, `none`), `community_engagement_months`,
`community_engagement_excluded_as`, `community_engagement_asked` and `community_engagement_due`.
Whether every month was answered, `community_engagement_answered`, is in the trace of the two rules.

## What is asked, and where it is kept

| Fact | Holds | Recorded |
|---|---|---|
| `community_engagement` v1 | One month: hours of work, community service and a work program; school and its credit or class hours; hardships (PHI) | For that month only |
| `community_engagement_exclusion` v1 | Former foster youth, caregiver, disabled veteran, medically frail, RI Works, treatment, postpartum, seasonal worker | From the application date |

A field left out was not asked. Said again, the fact on record is corrected: a month as a whole,
exclusions answer by answer laid over those before. Income is never kept here: it is the income
records.

They are asked on the application (`community_engagement` on a person in `POST
/v1/magi/applications`, and in `POST /v1/applications`), and after it:

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/magi/applications/{id}/community-engagement` | `evidence:record` | `204`: `{"person_id", "source", "months", "exclusions"}` recorded; `source` is `self_attested`, `document` or `caseworker` (435.557(b)(4)). `404` if the application is unknown or the person isn't on it; `422` for a month not given by its first day, credit or class hours without school less than half time, a hardship twice, or a month twice |

## On screen

A worker with `evidence:record` records answers on the page of a MAGI application: whom they are about
(only those applying), how the worker knows (`source`), and either one month or the exclusions. The
form says that a month recorded again replaces the one before, and that an exclusion left as "not
asked" keeps what is on record. The months offered run from a year before the application, which a
renewal can look back on, to the present one. High unemployment isn't offered as a hardship, because
Rhode Island doesn't offer it. The decision page shows how each month was decided
([magi-application.md](magi-application.md#on-screen)).

## Records checked first (435.557)

Before anyone is asked, everything on record is read (`EngagementReader`,
`app/services/community_engagement.py`), for each month assessed and the three before it:

- **Income** on record in force that month, and the weekly hours of hourly pay.
- **Medicare** Part A or B, and **stays**, on any day of the month (`EvidenceRepository.during`):
  a hospital, psychiatric hospital, nursing facility, rehabilitation or ICF/IID stay is the inpatient
  hardship; a correctional stay makes them an inmate; a substance use treatment stay, a treatment
  program.
- **Exclusions** on the day decided: `magi_answers.indian_health_eligible`; a VA disability rated
  100% or the `disability_benefit` `va_total_disability`; a disability found by SSA, the State
  review team or the Railroad Retirement Board, or SSI, SSDI, the State supplement or railroad
  disability (Social Security Act 1614, so medically frail); `snap_work_status.complying_with_ri_works`;
  a parent living with a child 13 or under, from the household; an approved SNAP decision covering
  the month that found them a work registrant (`snap.work_registration` in its trace).
- **Notices of noncompliance** given on the application, by the decisions that asked
  (`notice_delivery`).

No outside source is asked yet: there is no client for VA ratings, the TANF agency's compliance,
schools, Medicaid claims or encounter data, which 435.557(a) lists. When one is added it becomes
another record read here.

## Notices

Every MAGI notice from 2027 says what was found (435.556(d)). A notice of noncompliance has
everything 435.558(c) asks for: the months; how to show it, a deemed exception or an exclusion; the
day to answer by; how to send it, by any of the ways of 435.907(a); that Medicaid denied or ended
for it also means no premium tax credits for those months (Social Security Act 1902(xx)(7)(B),
26 U.S.C. 36B(c)(2)(B)); how to apply again; and the hardships offered, from the figure. For an
application it is a `pending` notice, given on the day it is dated; for someone covered, part of the
approval of their renewal. [medicaid-notice.md](medicaid-notice.md#community-engagement).

## Interpretations to confirm

| Question | Reading here | Sources |
|---|---|---|
| When does it start in Rhode Island? | January 1, 2027, held harmless through June 30, 2027 | 435.559(a); SMD #26-006; RI's December 10, 2026 request for April 1, 2027, pending |
| How many months before an application? | 1 | RI's published design; the State plan amendment not read |
| Hours from income when hours aren't documented (435.552(e)(2))? | Elected | Not published; only ever adds hours |
| Is a stay on record the inpatient hardship without a request? | Yes | 435.555(d)(1) has it on request; the stay shows it |
| Is what a person says enough through 2027? | Yes | 435.557(b)(2)(i), 435.952(c) |
| Is the 60-day renewal notice when a renewal "is initiated" for SMD #26-006? | Yes | `magi.renewal.notice_days`, 210-RICR-30-00-3 §3.2 |
| Is a change decided during the hold-harmless period held harmless? | Yes | SMD #26-006 names applications and renewals only |
| Which SSI-type findings make someone medically frail? | SSA, the State review team, RRB; SSI, SSDI, State supplement, railroad disability | 435.554(c)(5)(i), Social Security Act 1614 |
| What is "did not answer" when someone answered in part? | Not answered, unless every month is settled | Decision of 2026-12-23. CMS's metrics 12 and 13 don't say; 435.558(b)(2)(ii) treats a form not returned and one not sufficient alike; Performance Indicators 10c counts forms not completed as procedural |
| Is one answer about a month (say, hours of work only) an answer for it? | Yes: a month is asked about, and recorded, as a whole | None says |

## Not covered yet

- Electronic sources beyond the records on file (above).
- Outreach before the requirement starts (Social Security Act 1902(xx)(8)): nothing here sends it.
- More frequent verification between renewals (435.557(d)), an option Rhode Island hasn't taken.
- A reading of the answers on record: a worker's screen records them (#48,
  `frontend/src/case/EngagementPanel.tsx`), but neither it nor the person's
  [case view](case-view.md) shows what is already on record. A decision shows those it used.
