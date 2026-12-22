# When a later SNAP decision changes benefits

Issues #131, #149 and #157. Code: `api/app/services/snap_changes.py` (what changes and from when),
`api/app/services/notices.py` (`record_given`), `api/app/services/determinations.py` (`end`) and
`api/app/notices/snap.py`. Tests: `api/tests/test_snap_changes.py`, `test_notices.py`.

An application can be decided again after it was approved, for example because income changed. The
new decision may give more, less or nothing. **Nothing gets worse until the household was told in
time.**

## What happens

| The new decision | Notice | Takes effect |
|---|---|---|
| Denies (`fail`) | `termination` | When its notice is recorded as given, on the date in the notice |
| Gives less a month | `reduction` | The same |
| Changes something else: more a month, other members, reporting or a longer period | `change` | By itself, on the first of the month after the decision |
| Follows an [early approval](#after-an-approval-before-everything-is-verified) | `change`, `reduction` or `termination` | By itself, the day after the early approval ends |
| Is the same as the approval | `approval`, as before | Nothing changes |
| Is the same as a later change that already stands | None: 409 `same_as_before` | Nothing changes |
| Could only start after the certification period | None: 409 `period_over` | Nothing changes. The household applies again |

A decision made in [DEMO MODE](demo-mode.md) gets its notice, and never changes eligibility. Demos
and real decisions are not compared with each other.

## The dates

`snap.adverse_action.days` is the notice period: 10 days, from 7 CFR 273.13(a)(1) and
218-RICR-20-00-1 §1.14(B).

- **A reduction or an end** starts on the first of the month after the one in which the notice period
  runs out, counted from the day of the decision (273.12(c)(2)(i), RICR §1.13.1(D)(3)). Decided on
  December 14, it starts on January 1. Decided on December 22, it starts on February 1.
- **The notice has to be given early enough:** the notice period must be over before that day. For
  January 1, December 21 is the last day. After that, recording it is refused with a 422. Deciding
  again makes a notice with a later date.
- **Any other change** starts on the first of the month after the decision (273.12(c)(1), RICR
  §1.13.1(D)(2)). If the household was told about a reduction that has not started yet, a change that
  gives less than it gets now waits until that reduction would have started.

## Deciding a later month

Something can change during the certification period, such as a new job. Record the change with the
day from which it is true, then decide with `month`, the first day of a later month (#149). The
rules then use the facts, the ages and the figures of that day. The date of application and the start
of the certification period stay what they were.

**Which changes count:** every one on record. Rhode Island acts on all changes it learns of, also
those that a simplified reporter doesn't have to report (RICR §1.13.1(D)(1); 273.12(a)(5)(vi)(A)).

**From when:** the dates above, but never before that month.

`determine` answers 409, and records nothing, when the month can't be decided:

| `type` | Meaning |
|---|---|
| `not_approved_yet` | Only the month of application can be decided until the application is approved |
| `month_has_begun` | A decision changes nothing before next month, so decide for that one or later |
| `later_month_decided` | A later month was decided already. Deciding an earlier one, or the month of application, would lose what changed in between. Decide that month again, or a later one |
| `period_over` | The certification period ends before that month |
| `proof_first` | The [approval before everything is verified](#after-an-approval-before-everything-is-verified) ends before that month. Decide the month of application again with the proof, and then that month |

Two rules go by the month as well. Ages are those on its first day. Good cause for having no Social
Security number covers the month of application and one more (273.6(d)), so after that the person has
to be asked again. Expedited service and the amount for the first month are only worked out for the
month of application.

## Someone who joins or leaves

Issue #182. Code: `api/app/services/snap_joined.py`, table `snap_joined`. Tests:
`api/tests/test_snap_joined.py`.

A birth, or someone who moves in or out, is a change in who is in the household (RICR §1.13.1;
273.12(a)(1)(ii)). The application stays what was filed.

**Someone joins:** `POST /v1/snap/applications/{id}/joined`, with permission `evidence:record`.

| Field | Meaning |
|---|---|
| `since` | The day they joined. After the application date, and not in the future |
| `reported_on` | When the household told the agency. Not before `since`. The time limit of 273.12(c)(1)(ii) runs from it |
| `eats_together` | Whether they buy and prepare food with the applicant. They live with them |
| `person_id` | Someone on record already, such as from another household's application. What is on record about them stays, and they leave the groups they lived and ate with before |
| `given_name`, `family_name`, `birth_date`, `citizenship_status`, `disabled` | Anyone else, as on the application. All five, and only without `person_id` |

It answers `201` with `{"person_id": "…"}`. Ask about them with the requests for any person
([snap-answers.md](snap-answers.md)). Their answers are dated from `since`, and `changed_on` can be
later than that. `GET /records?on=` shows them on that day. `GET /joined` lists everyone who joined,
with names, birth dates and both dates, in the order they joined.

`422` when it can't be so: `change_not_after_application`, `born_after_joining`,
`reported_before_joining`, `person_not_found`, `person_merged`, or `already_on_application` for
someone listed already. Someone who left and came back lives and eats together again from that day.

**Someone leaves:** `lives-together` and `eats-together` with `together: false` and `changed_on`.
Nobody is taken off a list: the household is derived from the evidence, so they are no longer in it
from that day.

**Which month counts them.** A decision for a month reads the people on the application and those
who had joined by its first day. So a new person counts from the month after they joined, and a
decision for an earlier month leaves them out completely: nothing is asked about a time before they
were there. Someone who leaves is out from the month after as well. An increase therefore starts
with the month after the decision, as in [the dates](#the-dates), and a decrease waits for the notice
period.

**Someone who still gets SNAP in another household** doesn't take part in this one in the same month
(7 CFR 273.3(a)). The rule `snap.member` checks that first, from the eligibility on record of another
application, and nothing else is asked about them. Nothing of theirs counts here either: they are not
a member, like a student who can't take part (273.11(d)). They take part here from the first month
the other household no longer gets SNAP for them, once that household's change is decided.

**Not done here:** a supplement when an increase comes too late for that month's allotment
(273.12(c)(1)(ii)) goes with restored benefits (#171).

**An income, a bill or a resource** that begins or ends after filing is recorded with the requests
in [snap-answers.md](snap-answers.md#recording-an-answer) under "Added or ended after filing", and
counts by the same months.

## After an approval before everything is verified

Such an [approval](snap-determination.md#expedited-service-before-everything-is-verified) is for one
or two months and ends by itself. The next decision never cuts it short:

- **It starts on the day after the early approval ends,** also when it is decided later. So a
  household that brings its proof in time has no month without benefits. If it gives at least as much,
  it can start sooner, on the first of the month after the decision.
- **It takes effect by itself,** also when it gives less. Nothing that was granted is taken away, so no
  notice period applies, and there are no benefits to keep during a hearing. The notice still says
  what changes and how to ask for a hearing.
- **A denial** gets the notice `termination`: there are no benefits after the early approval.

Federal and State rules let a reduction start without advance notice when a *longer* period was
assigned (273.2(i)(4)(iii)(B), 273.13(b)(8), RICR §1.3.9(F)(3)(a)). These approvals are short, so
that isn't used. In the notice, `waits` says whether a change waits until the household was told.

**The system doesn't check whether the proof came in time.** A worker who gets it after the 30 days
has to decide whether the household applies again.

## The certification period never gets shorter

While a household stays eligible, its certification period may not be cut (273.10(f)(4)). RICR
§1.8(A)(1)(a) and §1.24.8(B)(2) say the same of a household that leaves ESAP: it keeps its 36 months.
So the notice and the eligibility use the later of the two ends. A longer period is allowed
(273.10(f)(5)), and the notice gives the new end.

## What counts as the benefits before

The baseline is worked out from the decisions on the application and the notices recorded by then, in
order. Nothing about it is stored. A reduction whose notice was not given before the next decision
never took effect, so the next decision is compared with what stood before it.

A notice given later doesn't count, so the notice of a decision always comes out the same.

## Eligibility

`DeterminationService.end` cuts short what earlier decisions on **the same application** granted.
Eligibility from another application is left alone. The part that stays is recorded again, with the
decision that ended it in `ended_by_determination_id`; what was on record before can still be read
([determinations.md](determinations.md#eligibility-segments)).

Deciding and recording a notice take the same lock on the application. The second one gets a 409
`already_being_decided` and can try again. Only the notice of the latest decision can reduce or end
benefits; for an older one the answer is 409 `decided_again`. Recording the same notice again, or in
the other language, changes nothing more.

## Interpretations to confirm

| Question | What the system does | Sources |
|---|---|---|
| What is the last day to ask for a hearing and keep the benefits? | The day before they change, which is never less than the notice period | 273.15(k)(1) and RICR §1.23(H) speak of the period of the notice |
| May a notice be shorter when the household reported the change itself in writing? | Not used. Everyone gets the full notice period | 273.13(a)(3) allows it |
| Does a disqualification for an intentional violation need this notice? | It is given | 273.13(b)(7), RICR §1.14(C)(1)(g) and §1.5.6(A)(2) don't ask for one |
| Is it an adverse action when a member can no longer take part, but the household gets no less a month? | No. It takes effect the next month, and the notice says who is left out | 273.13(a) speaks of reducing or ending a household's benefits |
| May a change that gives more wait until the next month? | Yes, always the first of the month after the decision | 273.12(c)(1)(i) sets the latest date from the day of the **report**, which isn't on record here. A worker has to decide in time |
| From which month does a change count that starts in the middle of one? | From the next month, the first in which it is true on the first day | 273.12(c) speaks of allotments, which are monthly. 273.10(c)(1) lets income be anticipated for part of a month |
| When does a decision count that follows an approval before everything is verified? | From the day after that one ends, never sooner if it gives less | 273.2(i)(4)(iii)(A), (B) and RICR §1.3.9(F)(4) give the first months without conditions on their amount |

## Not covered yet

- **Someone who joins the household** after the application, such as a newborn. The people on an
  application can't be changed yet, so this can't be decided here.
- **Recording every kind of change.** The [answer pages](snap-answer-pages.md) take the day of a
  change for what is on record, but can't add or end an income, bill or resource, and take no day in
  the future.
- **Changes expected later in the period** are only decided when a worker decides that month. Nothing
  reminds anyone.
- **Benefits too high in a past month** (overpayments and claims, 273.18, RICR §1.19 as it
  applies to them). Benefits too low in a past month are restored where 273.17 and RICR §1.19
  apply, through a worker's own request, not automatically: [snap-restoration.md](snap-restoration.md)
  (#171). The notice of an increase still names only the general right to ask for this.
- **The hearing decision notice to the household** (7 CFR 273.15(q)). Continued benefits during a
  hearing are now enforced in `take_effect` ([appeals.md](appeals.md), #47); only the written
  notice of the hearing officer's own decision is not built yet.
- **Changes for everyone at once,** such as the new figures each October (273.12(e)).
- **Sending the notice** (#44). A worker gives it and records that.
