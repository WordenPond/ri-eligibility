# How long a SNAP application has waited, and for whom (#159)

An application has to be decided within 30 days of filing. If it can't be, the household is told
that it is pending, and why (218-RICR-20-00-1 §1.3.8(A)(1); 7 CFR 273.2(g)(1), (h)). Who caused
the delay decides what can happen next:

- **The household,** only if the agency asked in writing for what is missing, offered to help get
  it, and gave it at least 15 days to answer, and those days are over (RICR §1.3.8(B)(1)(c)). The
  application can then be denied once 60 days have passed since filing (§1.3.8(A)(1)(b)). If the
  household acts by then, the same application goes on (§1.3.8(C)(1)(c)).
- **The agency,** in every other case. The application may not be denied for it, and the household
  keeps the benefits from the day it applied (§1.3.8(C)(2)).

The [notice of what is missing](snap-notice.md#an-application-that-is-not-decided-yet) does all
three things the agency has to do, so **a record of it being given is that written request**
([recording that it was given](snap-notice.md#recording-that-it-was-given-130)).

## Endpoint

`GET /v1/snap/applications/{application_id}/clock` takes `determination:read`. It records
disclosures of the application, its determinations and the notices given. 404 if the application
is unknown. 409 `parameters_not_reviewed` or `parameters_missing` if the days can't be used: outside
[DEMO MODE](demo-mode.md) only reviewed figures count.

```json
{
  "application_id": "…", "filed_on": "2026-11-04", "today": "2026-12-20", "days_since_filing": 46,
  "decide_by": "2026-12-04", "deny_after": "2027-01-03",
  "decided": false, "latest_determination_id": "…", "latest_outcome": "pending_verification",
  "asked": [{"determination_id": "…", "given_on": "2026-12-01", "due_on": "2026-12-16",
             "facts": [{"fact": "income", "person": "…", "fact_id": "…"}]}],
  "waiting_on": "household",
  "still_missing": [{"fact": "income", "person": "…", "fact_id": "…"}],
  "may_deny_from": "2027-01-04"
}
```

| Field | Meaning |
|---|---|
| `decide_by` | Day 30: the last day to decide, or to tell the household that the application is pending |
| `deny_after` | Day 60. The application can't be denied for what the household owes before the day after |
| `decided` | Approved or denied. A later month or a change that waits doesn't make it undecided again |
| `asked` | Each notice of what is missing that was given, once each, with the day it is due: `respond_within` days after it was given. `facts` are what it asked for, by person id. Not a disqualification, which the State verifies |
| `waiting_on` | `household` if something asked for is still missing after the day it was due. `agency` otherwise. `null` once decided |
| `still_missing` | What the latest determination still lists of what was asked for in writing and is overdue. What it lists that was never asked for is not the household's delay |
| `may_deny_from` | Only when it waits on the household: the day after day 60, or after the last day it was due if that is later. That is the day the notice names |

The days are `snap.application.days` (30, 15 and 60), in force on the day the application was
filed. The days run in Rhode Island's time zone. Determinations made in DEMO MODE count only in
DEMO MODE.

**The list of applications** (`GET /v1/snap/applications`) gives `decide_by` and `deny_after` for
each, or `null` when the days can't be used. To see the undecided ones near day 30, filter with
`decided=false` and `filed_to`.

## Denying for what the household did not give

`POST /v1/snap/applications/{id}/deny-for-missing-proof` takes `determination:create`. It is how a
worker confirms that the household caused the delay. It is refused with a 409 and records nothing
when:

| `type` | When |
| --- | --- |
| `already_decided` | The application was decided already. |
| `waits_on_agency` | The clock says `agency`: nothing asked for in writing is overdue. |
| `too_early` | Today is before `may_deny_from`. |

Otherwise the application is decided again without what is not verified (`leave_out_unverified`),
and `snap.eligibility` is given `not_given`. That is what the clock lists in `still_missing`, each
with the day of the latest overdue request and its due day. The rule then:

- denies with `SNAP-PROOF-NOT-GIVEN` only if the household still waits for something on that list;
- does not deny if the household would get something without it. It is approved on the rest, as
  any household left without what is not verified (RICR §1.4.2(D)(6)(b)), and what is missing can
  still be verified later;
- does not deny for anything else it lacks. An application that waits only for what nobody asked
  for in writing goes on waiting (§1.3.8(C)(2)).

`not_given` is an input of the determination, recorded with the source `caseworker`, so `replay`
gives the same result. The decision page doesn't show it; the notice lists it.

The denial notice says when the household was asked, by when, and the day it was told the
application could be denied, and lists what is missing by person (`SNAP-PROOF-NOT-GIVEN` in
`notices/snap/v1.yaml`). It has no separate list of what is left out. Under "What you can do now"
it adds that the household can bring what was asked for if it applies again (`next.bring_it`). See
the sample `tests/fixtures/notices/denial-proof-not-given.en.txt`.

## The worker's view

- **Applications list** (`/snap/applications`): day 30 and day 60 for each application that is not
  decided, marked "Past" once gone by. "Past" is worked out from the day on the worker's computer.
  The application page has the day in Rhode Island. The list leaves the days empty when their
  figures can't be used. "Oldest first" (`oldest_first=true`) puts the nearest deadline first,
  because both days follow the date of application. Choose it with "Decided: Not yet".
- **Application page** (`/snap/applications/{id}`), "Deadlines": the days since filing, day 30
  (marked when past and not decided), day 60, and whom the application waits on, with what that
  means. It lists each notice of what is missing that was given, with the day it was given, the
  day it was due and what it asked for, by person. It also lists what is still missing after its
  due day.
- **Deny for missing proof**: shown only when the application waits on the household. Before
  `may_deny_from` it shows only the day from which it can be denied. After that, a worker has to
  check a box first. The box confirms that the household did not give what it was asked for, did
  not ask for more time or for help it didn't get, and gave nothing that is still waiting to be
  recorded. The page then goes to the decision. A refusal from the API is shown with its reason,
  and nothing is recorded.

The words are under `clock` in `frontend/src/i18n/locales/{en,es}.json`.

## The month of application after the household's delay

If the household caused the application to wait past day 30, it is not entitled to the month of
application, and benefits start with the next month (7 CFR 273.2(h)(2)(ii); RICR
§1.3.8(C)(1)(b), (d)). Its certification period starts then too, because that is the first month it
is eligible to take part in (273.10(f)) (#132).

Every decision on the application works it out from the records (`app/services/snap_delay.py`).
The household was late on day 30 only for what, all at once:

- it was asked for in a notice of what is missing that was recorded as given, due before day 30
  (`due_on < decide_by`), so it had its 15 days by then;
- was still open in the last decision made by day 30, and that decision could not have gone on
  without it. If the household would have got something without what was not verified, the agency
  could have decided on day 30 (RICR §1.4.2(D)(6)(b)), and the delay is the agency's;
- has not come, or came after day 30. Proof came on the day the worker says it was seen
  (`verified_on`), not the day it was recorded. An answer came on the day it was given. What
  another source contradicts or USCIS is checking is the agency's to settle, and what can't be
  traced to a record counts as in time.

A decision made by day 30, or after an approval or denial made by then, loses nothing. Without the
days figures, nobody is late. What was late goes into the decision as `late_on_day_30` (fact, person
id, the day asked, the day due, the day it came), recorded from `caseworker`, so `replay` gives the
same result.

- `snap.allotment`: `initial_month_allotment` is 0 and nothing is issued with the next month.
- `snap.certification`: `certification_start` is the next month, so the period also ends a month
  later.
- The approval notice lists the months from the next month, and says why the month of application
  is not paid: when the household was asked, by when, day 30, and what it was asked for, by person
  (`benefits.not_paid`). See `tests/fixtures/notices/approval-month-not-paid.en.txt`. Like any
  approval, it tells the household how to ask for a hearing.
- The decision page says "Not paid" for the month of application, and why.

## Settled here, until a reviewer decides

- **15 days or day 60.** RICR §1.3.8(C)(1)(a) and §1.3.7(A)(4) allow a denial 15 days after a request
  without an answer. §1.3.8(A)(1)(b) gives the household until day 60. Day 60 is used, which helps
  the household (#159).
- **15 days, not 10.** The federal minimum is 10 days (273.2(f), (h)(1)(i)(C)). Rhode Island asks for
  15 (§1.3.8(B)(1)(c)(2)).
- **A worker confirms the denial.** Nothing denies an application on its own when a day passes.
- **From the next month, in full,** after the household's delay, as 273.2(h)(2)(ii) says, not "from
  the date the household provides the required documentation" (RICR §1.3.8(C)(1)(d)), which can
  give less (#132).
- **No reopening is needed.** RICR §1.3.8(C)(1)(c) lets a household that acts within 60 days of
  filing go on with the same application. A denial here comes only after day 60, so that time is
  over by then. Until then, whatever the household brings is used in the same application. After
  a denial it applies again, as the notice says.
- **Missed interviews and work registration** (§1.3.8(B)(1)(a), (b), (d)) are never the
  household's delay here. An interview is recorded, held or missed
  ([snap-determination.md](snap-determination.md#the-interview), #45), but the clock doesn't read it
  yet; work registration isn't recorded.

## Not yet

- **Restoring benefits lost** to the agency's delays past day 60 (273.2(h)(4)(ii), #171).
