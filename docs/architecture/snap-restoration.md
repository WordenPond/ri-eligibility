# Restoring SNAP benefits lost in a past month

Issue #171. Code: `api/app/services/snap_restoration.py` (whether and how much),
`api/app/services/snap_restoration_notice.py` and `api/app/notices/snap_restoration.py` (the
notice), `api/app/models/restoration.py` (the record), `api/app/routes/snap_restoration.py`,
migration `0024`. Params: `api/params/snap/restoration/`. Tests: `api/tests/test_snap_restoration.py`.

A later decision can find that a household should have got more. `snap-changes.md` says what that
changes from then on. It never looks backward: nothing the household got before is touched, and
the notice of the increase only names the general right to ask for a check. This page is that
check: a worker asks explicitly, for one past month of one application, and the system says
whether the household was underpaid for it, and if so restores what it lost (7 CFR 273.17;
218-RICR-20-00-1 §1.19).

## What the rules say

Benefits lost through the agency's error, or a disqualification later reversed by a hearing or a
court, are restored for up to `snap.restoration.lookback_months` (12) months before whichever
came first: the household's request to have this checked, or the agency discovering or being told
of the loss (273.17(a)(1), (2); §1.19(A)(1), (6)). A second trigger is separate: if the agency
fails to act within `snap.restoration.agency_action_days` (10) days of a household reporting a
change that would raise its benefit, the gap between when the higher amount should have started
and when it actually did is restored too (273.12(c)(1)(i); §1.13.1(D)(1)(c), (D)(2)).

**Never restored:** a month lost through the household's own fault — not reporting a change that
would have helped, not giving verification without good cause, or its own incorrect information
(§1.19(D)). No dollar minimum exists in either source, and none is applied.

**The amount.** For each month, the correct allotment less the one actually paid (273.17(d);
§1.19(B), (C)). **The method is a lump sum only,** added to the next issuance (273.17(f);
§1.19(H)). Rhode Island's rule has no household-installment option, unlike 7 CFR 273.17(f)(1), so
none is offered here.

**Out of scope.** Overpayments and claims (273.18) are a different matter: this system has no
concept of a claim, so nothing here offsets a restoration against one (as 273.17(d)(4) and
§1.19(F) would ask for if one existed). A household whose membership changed since the loss is
restored to whichever one now holds a majority of the people who were members then, or else the
one with the head of household then (273.17(g); §1.19(I)). This system has no way to reconstruct
household membership as it stood at an earlier time — an application's people can't be changed
after it is filed (`snap-changes.md#not-covered-yet`) — so that case cannot arise yet, and
`RestorationService` does not attempt it. If it ever becomes ambiguous which household a
restoration belongs to, the service raises nothing special for it today; a reviewer should treat
that as a gap, not a silent wrong answer, until #171's simplifying assumption (one household
throughout) is revisited.

## How fault is found

**There is no worker-asserted fault flag.** A worker only names the month and, if it matters, the
day the household asked for the check. Everything else is read from the evidence trail:

1. `snap.eligibility` is run again for the month with every fact now on record
   (`RestorationService._correct`), the same way a determination always is, but directly through
   `DeterminationService.determine` rather than `SnapDeterminationService.determine`: nothing here
   is a decision on the application, so none of `SnapChanges.check_month`'s forward-only guards
   apply, and nothing here calls `decided` or asks for a notice of its own eligibility effect. The
   result is recorded as its own determination (so it can be explained and replayed), but grants no
   eligibility and changes nothing (`DeterminationService.grant` is never called for it).
2. What actually stood for the month is read from the decisions already on the application
   (`SnapChanges.standing_on`, the same reconstruction `snap-changes.md#what-counts-as-the-benefits-before`
   uses, extended to return the governing decision itself, not only a certification end date).
3. If the correct amount is no more than the actual one, there is nothing to restore
   (`no_difference`).
4. Otherwise, the trace of the correct run is compared with the trace that stood, leaf input by
   leaf input (`_changed_facts`). An input tied to no evidence record (a changed rule or policy
   figure, say) is never the household's doing. An input tied to a record is checked against when
   that record was last reported or verified (`reported_on`, as `SnapRecords` reads it, the field
   `snap-answers.md` describes):
   - **Reported or verified by the day the original decision was made:** the agency had it and
     still decided the month incorrectly — `agency_error`.
   - **Reported at least `snap.restoration.agency_action_days` days before the benefit month
     began:** the agency had the time 273.12(c)(1)(i) gives it to act and didn't —
     `late_on_reported_change`.
   - **Reported only after the decision, and not early enough for the 10-day trigger either:**
     the household's to give sooner — `household_fault`, and nothing is restored.
5. Separately, and first: if someone barred by an intentional-violation disqualification when the
   month stood can take part in the correct run, the disqualification was reversed —
   `reversed_disqualification`, restored regardless of any evidence-trail timing (273.17(e);
   §1.19(G): reversing a disqualification is never the household's fault).
6. Only once a restorable reason is found does the 12-month lookback apply: a month outside it is
   `outside_lookback`, not restored, whatever caused the shortfall.

A month can be `agency_error` even with no original decision at all (nobody decided it, so the
household got nothing where it should have gotten something): `standing` is then `None`, the
actual amount is 0, and every input in the correct run counts as new, so there is nothing to
compare to a decision date — the month is agency error if restorable at all, never the household's
fault for a month nobody ever decided.

That month has to be one the application covers: its month of application or a later one, or for
a recertification the first month of its new period or a later one. An earlier month is refused
(`before_application`), since no application ever owed it there. The one exception is an
application filed after the household's period ended, delayed by the agency's fault
(`SnapDeterminationService.restored_from`, [snap-recertification.md](snap-recertification.md#filed-after-the-period-delayed-by-the-agency)):
it owes the months from the day its new period should have begun, which can be the month before
the month of application (7 CFR 273.14(e)(3); 218-RICR-20-00-1 section 1.7(D)(3)(d); #45). That
month is worked out with `restored_from`, so it is paid in full.

## The record

`RestorationRecord` (table `restoration`) is the accounting system 273.17(h) and §1.19(J) ask for:
insert-only, one row per month checked, naming the two determinations compared
(`original_determination_id`, null if none stood; `correct_determination_id`, always present),
the amounts, whether it is restorable, the restored amount (always 0 when it is not), the reason,
and the date and lookback months the 12-month cutoff was counted with. It is never updated: asking
again for the same month records a new row, never replacing the old one.

**DEMO MODE** ([demo-mode.md](demo-mode.md), #136): outside it, `check` refuses with
`parameters_not_reviewed` unless every figure the check needs has been reviewed, the same as any
determination. In DEMO MODE it goes on with drafts. `demo` is true, for good, if either
determination compared used one; the notice shows the same `DEMO MODE` label as a determination's,
and nothing it says should be read as a real restoration.

## Endpoint

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/snap/applications/{application_id}/restoration` | `determination:create` | `201` and the result |
| `GET /v1/snap/applications/{application_id}/restoration/{restoration_id}/notice` | `determination:read` | The notice, in English or Spanish |

`POST` takes `{"benefit_month": "2026-11-01", "requested_on": "2026-12-01"}`; `requested_on`
defaults to today. `benefit_month` must be the first of a month, refused with 422 otherwise (like
`determine`'s `month`). Nothing here is automatic: a worker calls this once, for one month, after
a reason to suspect a past underpayment (a later decision that raised the benefit, a household's
complaint, or a late-acted-on report). 409s follow the same shape as `determine`'s:
`already_being_decided` (the same advisory lock `determine` takes, so the two can't race over what
stood), `before_application`, `parameters_not_reviewed`, `parameters_missing`.

## The notice

Unlike a determination's notice, which is always rendered fresh from the determination
(`snap-notice.md`), a restoration's notice is rendered from the stored `RestorationRecord` alone:
every figure it needs, including the lookback months in force when it was checked, was already
copied onto the row, so it reads the same way for good. It says what was restored and why, cited
to 273.17/§1.19, or, when nothing is restored, why not — a household that was at fault, a month
outside the lookback, or no difference at all. The words are in `api/notices/snap/v1.yaml` under
the `restoration.*` and `title.restoration.*` keys, English and Spanish side by side.

The ordinary change notice (`change.earlier_months` in `new_benefits()`,
`api/app/notices/snap.py`) still only tells the household, in general terms, that it can ask the
office to check earlier months, cited to 273.17(a), (f): it is rendered from the determination
alone and must stay the same every time, so it cannot say what a later, separate restoration check
found. The restoration check's own notice is where an actual result is said.

## Limits

- **One household throughout** is assumed, as above (273.17(g); §1.19(I) not implemented).
- **No claim offset** (273.18) exists to apply, because no claim exists as a concept here.
- **No dollar minimum.** Any positive difference is restored.
- **A worker decides when to check.** Nothing runs this automatically inside `determine`, and
  nothing reminds a worker to.
