# Medicaid renewal (MSP, EAD, LTSS, MAGI)

Issue #45. Code: `api/app/rules/programs/medicaid/renewal.py` (`medicaid.renewal_response`,
`renewing`), `api/app/services/medicaid_renewals.py` (`RenewalReader`),
`api/app/services/medicaid_changes.py` (a renewal's baseline and its effective date) and
`api/app/notices/medicaid.py` (the renewal form). SNAP's recertification (7 CFR 273.14) is in
[snap-recertification.md](snap-recertification.md).

## What a renewal is

A renewal is a **decision on the month a period ends**, on the application that granted the period
or on any filing linked to the same case ([case.md](case.md)). Nothing is filed for it: the
renewals queue ([task-queues.md](task-queues.md)) links to that application's decide page with the
month chosen, and the decision reads whatever evidence is on record that day. That is the ex parte
renewal of 42 CFR 435.916(a)(2): renewed on the information available, with no form, when it is
enough.

A month is a renewal for a person when one of their current segments of the same program ends as
the month begins (`upper` is the month), was not cut short by a later decision
(`ended_by_determination_id` is empty), and was granted on an application of the same case. A
month in the middle of a period is decided as before. So is the month of application after an
earlier month was approved: a month before the application is a period of its own, which nothing
renews, and its coverage doesn't go on (`renews`, #332).

## When a renewal is initiated

By its **first electronic check or its first decision, whichever comes first** (#365, decision of
2026-12-24). CMS calls a renewal initiated "when a state first begins the ex parte process, which is
typically when a state begins to check reliable data sources and other available information"
(Eligibility Processing Data Report Specifications, version 5, metric 4; 42 CFR 435.916(a)(2)).

- **Decisions** are on record with their month, so a decision on the renewal month says it itself,
  whatever its outcome. One made in DEMO MODE doesn't count.
- **Checks.** What a source found is kept for whichever program asks next, SNAP too, and names no
  month. So `income-check`, `asset-check` and `status-check` take an optional `month`, the month the
  check is for, as `/determine` does (without it, the month of application). When that month renews
  someone's period, the fact `renewal_check` is recorded about them (`app/services/renewal_checks.py`):
  the application, the month, what was asked about and the day. **Send the month of the renewal with
  each check made for it**, or only the first decision counts.
- **Whose.** Everyone on the application whose period the month renews, once somebody on it was
  asked about: someone without a Social Security number is renewed on what was found about the
  others.
- **Nothing is worked out ahead or stored as waiting.** The day is worked out on each read
  (`Records.begun`). That a source was asked is no change in someone's circumstances (the task
  queues) and nothing they sent (the 90 days [below](#reconsideration)).
- **Checks from before this was recorded** don't say which renewal they were for. One made after
  the period was granted, about anyone on its application, may have begun it, so the day stays
  unknown wherever that makes a difference ([reports.md](reports.md#cms-eligibility-processing-data)).

## When what is on record doesn't decide it

A decision on a renewal month that would be `unknown` or `pending_verification` asks for a
**renewal form** (435.916(a)(3)(i); for the groups not decided by MAGI, (b) lets a State do the
same, and Rhode Island does, 210-RICR-40-00-2 §2.9). Each application rule ends with `renewing`,
which adds `medicaid.renewal_response` beside what it decided:

| On record | Outcome | Values |
|---|---|---|
| No renewal form given for the month yet | unknown | `renewal_form_asked` |
| A form given, its days not over | unknown (or the rule's own `pending_verification`) | `renewal_form_asked`, `renewal_respond_by` |
| A form given, its days over | fail, `MEDICAID-RENEWAL-NOT-ANSWERED` | `renewal_respond_by` |

The days are `medicaid.renewal_response_days` (30, the floor of 435.916(a)(3)(i)(B)), counted from
the date of the **latest** form given for the month. The forms are the notices of kind `renewal`
recorded as given for that application, person and month (`notice_delivery`); nothing else is
stored. A decision that is decided either way (pass or fail on its own terms) never asks for a
form, and the decision made after the days doesn't change while the evidence says what it said.

`income_check`, `asset_check` and the other reasonable-compatibility steps decide their own
question without `renewing` (`without_renewal`), so a renewal form never stands in for a
compatibility result.

## The renewal form

The notice of a decision that asks for one (`GET /v1/determinations/{id}/notice`, kind `renewal`)
is the form. It has, in English and Spanish (`api/notices/medicaid/v1.yaml`):

- the program and the last month of the period renewed (`decision.renewal`);
- what was used the last time, the figures of the decision that granted the period
  (435.916(a)(3)(i)(A));
- what is needed, by category, from the facts the decision waits on: income, resources, Medicare,
  immigration status, disability or level of care, household, other;
- the day to send it by, 30 days from its date (435.916(a)(3)(i)(B)), the ways to send it, and that
  nobody has to come in for an interview ((a)(3)(iv)). It is signed under penalty of perjury
  ((a)(3)(i)(B), 435.907(f)); when it comes back, a worker records who signed it
  ([signed-forms.md](signed-forms.md));
- that the coverage ends if it doesn't come, with notice and a fair hearing, and that it can still
  be sent within 90 days after the coverage ends ((a)(3)(iii)).

As for a SNAP notice of what is missing, it can be recorded as given only on the day it is dated,
and not once a later decision was made for the same person: give that one's notice instead. The
day recorded starts the 30 days.

## When the renewal takes coverage away

A renewal that fails, or places someone in a lesser group, is a termination or reduction like any
other (#44): it takes effect only once its notice is recorded as given, `medicaid.adverse_action_days`
(15) ahead (42 CFR 431.211). At renewal the baseline is the segment that ends with the period, and
the effective date is the period's end, or the first of the month after the notice's days if that
is later. When it is later, the coverage on record goes on until then: the segment is extended
(`DeterminationService.continue_until`), with the renewal decision as what ended it. Whatever was
granted from the same month by a later decision starts when the late notice allows.

Under the rules as they stand a renewal never actually reduces: QI is decided by calendar year, MAGI
groups are never ranked one below another and EAD and LTSS have one group each. The code handles a
reduction anyway, and a test records a segment directly to show it.

## MAGI's renewal notices

210-RICR-30-00-3 §3.2.2(A)(3) (version effective 2025-08-28) asks for two notices, and both are
the notices of decisions already described here:

- **(a), at least 60 days before the renewal date:** the result of the review, with what it was
  based on. Either nothing more is needed (passive renewal: the decision of the renewal month on
  the evidence on record), or the notice asks for documents (modified passive renewal: the
  renewal form, `kind` `renewal`). The renewals queue shows a MAGI case from
  `magi.renewal.notice_days` (60) ahead.
- **(b), "a formal notice … with the State's final renewal decision if eligibility is
  discontinued", "at least fifteen (15) days prior to the eligibility continuation or termination
  date":** the termination notice of the renewal that fails. It takes effect only once given, at
  least `medicaid.adverse_action_days` (15) ahead, and the coverage goes on until then
  ([above](#when-the-renewal-takes-coverage-away)). The same paragraph gives at least 30 days to
  answer, which `medicaid.renewal_response_days` is.

§3.2.2(A)(3)(c) allows reinstatement without a new application within 90 days after eligibility
is terminated: the reconsideration below.

## Coverage while a renewal is not decided

The agency must "continue to furnish Medicaid regularly to all eligible individuals until they
are found to be ineligible" (42 CFR 435.930(b)). A period on record that ended by its own term
goes on while its renewal is not decided, whether or not anyone has started it
(`RenewalReader.goes_on`). It is decided once a later period is granted from the day it ended,
or a decision of that month on the same case fails and the household was given its notice
(42 CFR 431.211). A failure whose notice was not given yet leaves it going on.

Nothing is stored for it: it is worked out on each read (ADR 0008; never a "waiting" flag), and
the segment on record keeps its end. The case view shows it (`coverage[].goes_on`, "the coverage
goes on until its renewal is decided"), and the renewals queue lists the case until it is
decided.

## Reconsideration

Sent within 90 days after the coverage ends (`medicaid.reconsideration_days`, 435.916(a)(3)(iii),
210-RICR-30-00-3 §3.2, 40-00-2 §2.9), the form and what it asks for are decided on the same
application: a decision for the renewal month that passes grants from the end of the period, with
no gap. The termination notice gives the day.

After those days a new application is needed. The month is refused (409 `reconsideration_over`)
when its latest decision for the person is a failure with `MEDICAID-RENEWAL-NOT-ANSWERED` whose
notice was given, the days counted from the day it took effect (the first day without coverage,
`RenewalReader.ended_unanswered`) are over, and nothing shows that the form came by then. What
counts is when it came, not when it is decided:

- `/determine` takes `received_on`, the day a worker says the form or what it asked for was
  received (422 if still ahead). Within the days, it is decided again; after them, refused. The
  decide page asks for it.
- A renewal form recorded with who signed it ([signed-forms.md](signed-forms.md)) counts on the day
  it came, so the worker needs to give no `received_on` then.
- Without either, anything about the person, under any record merged into theirs, recorded or said to
  have been reported within the days (`RenewalReader.recorded_between`, every evidence table with
  a person; never FTI) lets it be decided again.

A failure whose notice was not given ended nothing (42 CFR 431.211), so it is never refused.

## Interpretations to confirm

| Question | What is built | Sources |
|---|---|---|
| A form given again: from which form do the 30 days run? | From the latest, the reading that favors the person | 435.916(a)(3)(i)(B) counts "from the date of the renewal form" |
| How many days to answer? | 30, the federal floor, for every program | 435.916(a)(3)(i)(B); 40-00-2 §2.9 (30 days); 30-00-3 §3.2.2(A)(3)(b) ("at least thirty (30) days from the date of the renewal notice"); MAGI's 60 days in §3.2.2(A)(3)(a) are a notice lead time, not days to answer |
| From when are the 90 days counted? | The first day without coverage | 435.916(a)(3)(iii) "after the date of termination" |
| What the form asks about | Categories of the facts the decision waits on, never values | 435.916(a)(3)(i)(A) |

## Decided (2026-12-21)

| Question | Decision | Sources |
|---|---|---|
| Within the 90 days: by what day? | The day the form or what it asked for was received, which a worker gives; not the day it is decided | 435.916(a)(3)(iii) "if the individual subsequently submits the renewal form within 90 days" |
| Without a day given | Decided again if anything about the person was recorded, or said to be reported, in the 90 days; refused only when nothing was. That reading favors the person | 435.916(a)(3)(iii) |
| Coverage while a renewal is overdue | Goes on until the renewal is decided, worked out on read, even for a renewal nobody has started. That reading favors the person | 435.930(b) |
