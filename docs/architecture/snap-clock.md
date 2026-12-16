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

## Settled here, until a reviewer decides

- **15 days or day 60.** RICR §1.3.8(C)(1)(a) and §1.3.7(A)(4) allow a denial 15 days after a request
  without an answer. §1.3.8(A)(1)(b) gives the household until day 60. Day 60 is used, which helps
  the household (#159).
- **15 days, not 10.** The federal minimum is 10 days (273.2(f), (h)(1)(i)(C)). Rhode Island asks for
  15 (§1.3.8(B)(1)(c)(2)).
- **A worker confirms the denial.** Nothing denies an application on its own when a day passes.
- **No reopening is needed.** RICR §1.3.8(C)(1)(c) lets a household that acts within 60 days of
  filing go on with the same application. A denial here comes only after day 60, so that time is
  over by then. Until then, whatever the household brings is used in the same application. After
  a denial it applies again, as the notice says.
- **Missed interviews and work registration** (§1.3.8(B)(1)(a), (b), (d)) are not recorded here, so
  they are never the household's delay.

## Not yet

- **Which month is paid** after a delay the household caused (#132).
