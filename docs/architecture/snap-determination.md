# Deciding a SNAP application

Issue #113. Code: `api/app/services/snap_determinations.py` (reads the evidence),
`api/app/rules/programs/snap/eligibility.py` and `reported.py` (the rules),
`api/app/routes/snap_applications.py`, `api/app/schemas/determination.py`, migrations `0014` and `0015`.
Tests: `api/tests/test_snap_determinations.py`, `test_snap_eligibility.py`,
`test_snap_reported.py` and `api/golden/snap/`.

A worker asks for a decision on an application. The service reads the evidence, runs the rule
`snap.eligibility` ([snap.md](snap.md)) and records the result
([determinations.md](determinations.md)). Once more facts are known the worker asks again: each
request records a new determination, and none is ever changed.

**A pass is not yet a full certification decision.** No rule here checks, or asks about:
- State residency (7 CFR 273.3, RICR §1.4.1);
- the applicant's identity (273.2(f)(1)(vii), RICR §1.6.7(A)), except
  [before everything is verified](#expedited-service-before-everything-is-verified);
- members on strike (273.1(e), RICR §1.4.4);
- the income and resources of a permanent resident's sponsor (273.4(c), RICR §1.5.8);
- benefits cut by a sanction in another program, such as RI Works (273.11(j), RICR §1.5.9);
- resources given away in the three months before applying (273.8(h), RICR §1.5.5(O)).

Nor are all the special cases of income, expenses and resources covered. See
[Not covered yet](#not-covered-yet).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/snap/applications/{application_id}/determine` | `determination:create` | `201` and the determination |
| `GET /v1/determinations/{determination_id}` | `determination:read` | The same, as recorded |
| `GET /v1/determinations/{determination_id}/notice` | `determination:read` | The notice to the household: [snap-notice.md](snap-notice.md) |

Only eligibility workers and supervisors hold these permissions. An unknown id is a 404.

`determine` takes an optional body, `{"leave_out_unverified": true, "month": "2027-02-01"}`. See
[Deciding without what is not verified](#deciding-without-what-is-not-verified) and
[a later month](snap-changes.md#deciding-a-later-month). Without `month`, it decides the month of
application.

`determine` answers **409 when nothing can be decided**, and then nothing is recorded. The error
has the shape of a validation error: `{"detail": [{"type", "loc", "msg"}]}`.

| `type` | Meaning |
|---|---|
| `parameters_not_reviewed` | A figure the decision needs is an `llm-draft` no person has approved. Today every SNAP figure is one, so only [DEMO MODE](demo-mode.md) decides anything |
| `rules_not_in_force` | There are no SNAP rules here for the month of application. They start with November 2026 |
| `person_merged` | The record of someone on the application was merged into another |
| `already_being_decided` | Another request is deciding it right now. Try again |
| `not_approved_yet`, `month_has_begun`, `later_month_decided`, `period_over`, `proof_first` | That month can't be decided: [why](snap-changes.md#deciding-a-later-month) |

### The response

```json
{
  "determination_id": "…", "application_id": "…", "created_at": "…",
  "program": "snap", "rule_id": "snap.eligibility", "rule_version": 1,
  "dates": {"application_date": "2026-11-04", "benefit_month": "2026-11-01", "…": null},
  "demo": true, "draft_parameters": ["snap.abawd.limits", "snap.allotment.counts", "…"],
  "outcome": "pass",
  "reason_codes": [],
  "values": {"monthly_allotment": "668", "certification_end": "2027-10-31", "…": "…"},
  "facts_needed": [],
  "facts_to_verify": [],
  "facts_without_effect": [],
  "trace": {"…": "the explanation tree, see rules.md"}
}
```

**`demo`** means that it was decided with the draft figures in `draft_parameters`. Whatever the
outcome, it is no real decision and makes nobody eligible: [demo-mode.md](demo-mode.md).

| `outcome` | Meaning |
|---|---|
| `pass` | Eligible. Each member who can take part has an eligibility segment from the application date through `certification_end` |
| `fail` | Denied, for `reason_codes` |
| `unknown` | `facts_needed` lists what nobody has answered. `monthly_allotment` and the figures behind it are not given, because they could turn out wrong |
| `pending_verification` | Everything is answered, but `facts_to_verify` has to be verified. `monthly_allotment` goes by what was reported, except that nobody is turned down over something about which another source has different information, and no disqualification counts before it is verified. If it isn't given, what was reported is over a limit. Nobody is eligible yet |

**`values`** holds what the rule concluded. Amounts are strings, and dates are `YYYY-MM-DD`.

| Value | When | Meaning |
|---|---|---|
| `household` | Once known | Everyone who buys and prepares food together, by person id |
| `expedited`, `benefits_due_by` | Once known, unless denied | Expedited service, from what was reported, even if another source has different information |
| `member_roles` | Not `unknown` | Each one's part: `member` takes part; the income of `excluded_full` counts in full, and of `excluded_prorate` less a share; `nonmember` is a student who doesn't count |
| `ineligible_members` | Not `unknown` | Who can't take part, with the reason codes |
| `snap_household_size`, `gross_income`, `net_income` | Not `unknown`, once worked out | The eligible members only; monthly amounts |
| `monthly_allotment`, `initial_month_allotment`, `issued_with_next_month` | Eligible, also provisionally | The benefit, and the prorated first month |
| `certification_type`, `certification_months`, `certification_start`, `certification_end` | The same | The period; `certification_end` is its last day |
| `postponed_proof_due_by` | Approved [before everything is verified](#expedited-service-before-everything-is-verified) | By when the rest has to be verified. `facts_to_verify` and `facts_needed` say what that is |
| `reporting`, `interim_report_month`, `report_income_over` | The same | What the household has to report |
| `members_until` | The same | The last day for members who can take part for a limited time only. Someone with good cause for having no Social Security number yet gets the month of application and one more (273.6(d)). Their eligibility ends then, so decide the household again before that day |
| `monthly_allotment_without_unverified` | `unknown` or `pending_verification` | What the household would get without the facts that aren't verified. The same as `monthly_allotment` when only a disqualification is open. Not given when it would get nothing, or when something else is still open |
| `household_choices` | The household has to choose whether to include a foster child or a boarder | For each choice: who is `included`, the `outcome` and the `monthly_allotment` as far as known. See [below](#including-a-foster-child-or-a-boarder) |
| `monthly_allotment_if_verified` | `leave_out_unverified` was sent and made a difference | What it would get once they are verified. It never counts a disqualification |

**Reason codes.** `reason_codes` says why the household was denied: `SNAP-GROSS-OVER`,
`SNAP-NET-OVER`, `SNAP-RESOURCES-OVER`, `SNAP-NO-BENEFIT`, `SNAP-HH-RESIDENCE`,
`SNAP-HH-BOARDER` or `SNAP-HH-NO-ELIGIBLE-MEMBER`. `ineligible_members` says why a person can't
take part, whatever the outcome: `SNAP-DISQ-IPV`, `SNAP-DISQ-WORK`, `SNAP-DISQ-FLEEING`,
`SNAP-DISQ-FELONY`, `SNAP-SSN-REFUSED`, `SNAP-STATUS-INELIGIBLE`, `SNAP-LPR-NO-CONDITION`,
`SNAP-ABAWD-TIME-LIMIT`, `SNAP-STUDENT-INELIGIBLE` or, when the household was decided without
them, `SNAP-NOT-VERIFIED`.

## Deciding without what is not verified

Some facts only add to what a household gets. They have to be verified before they count, but they
needn't hold up the rest:

| Not verified yet | What the household can be decided without |
|---|---|
| A medical, child support, heating or cooling bill, or energy assistance | The deduction (273.2(f)(3)(ii), RICR §1.5.7(C)(4)(a)) |
| A disability benefit | Being treated as a household with a disabled member |
| A noncitizen's status, the conditions for permanent residents, or the hours of work or unfitness that lift the time limit | That member. Their income counts like that of others who can't take part (273.2(f)(1)(ii), RICR §1.4.2(D)(6)(b)) |
| That someone applied for a Social Security number, or had good cause not to | That member, as above (273.6(b)(2)(ii), (d)) |

**Income and resources are never left out.** They have to be verified first.

**Heating and cooling bills need no proof in the Elderly Simplified Application Project** (ESAP):
nobody in the household earns, and every adult is elderly or disabled. Its word is enough unless
something contradicts it (RICR §1.24.5(B)(1)). If it is in the project only through a disability that
is left out, its bills are left out as well, and `facts_to_verify` lists them too.

The household is assessed on everything it reported, and again only on what is verified. What
happens next depends on the two results:

1. **They come to the same benefit.** The household is decided, and nothing is left to verify.
   The exception is a fact that [another source contradicts](#a-fact-that-another-source-contradicts).
   It may turn out to be more than was reported, so the result waits as in 2.
2. **They differ.** The result waits, as `pending_verification`, and gives both amounts. The
   worker tells the household that it can be decided without the fact.
3. **The household chose that, or its 30 days are over.** The worker sends
   `leave_out_unverified: true`. The household is decided on what is verified, and
   `facts_to_verify` still lists the rest.
4. **It would get nothing that way.** The application keeps waiting, whatever was sent. But a
   household that is over a limit even with its bills allowed is denied at once, because no proof
   could help (273.2(f)(3)(ii), last sentence). It still waits
   - if another source contradicts one of the bills,
   - if anything else has to be settled, such as savings that another source contradicts, or
   - if several bills are open and one of them brings the utility allowance: then proof of only some
     of them could help.

**Nothing is left out while a question is open** that could make the proof unnecessary. Say that Ben
reported being unfit for work, which isn't verified, and nobody has asked in which months he used
the three-month time limit. With a month left, he can take part anyway. So `leave_out_unverified`
gives `unknown` first, with `countable_months_used` in `facts_needed`, and before that no
`monthly_allotment_without_unverified` is given. In the same way, a finding of disability is left
out only once `disability_benefit` is answered: another benefit could show the disability.

**Nobody is denied while an open question and the proof could help together** either. Say that a
family is over the limits only without a child support bill that isn't verified, and whether
everyone in it receives SSI or RI Works is not known yet. If they all do, proving the bill makes
them eligible. So the result is `unknown`, with that question in `facts_needed`, and not a denial.
Since C19 every household has the TANF-funded service, so this happens only where something keeps a
household from categorical eligibility.

The choice is stored in the determination's input, so it can be explained and replayed. It leaves
out everything that isn't verified at once, so ask for the proof first. Proof that comes later is a
change: verify the fact and decide again.

Nothing here counts the days. `leave_out_unverified` is for a worker to send, and no application is
denied because proof never came (273.2(h)). An application that is not decided yet has a
[notice of what is missing and by when](snap-notice.md#an-application-that-is-not-decided-yet)
(#159).

### What makes no difference

A household is decided at once without an unverified bill when the decision would be the same with
it: it is over a limit even with its bills allowed, or a bill is too small to change the benefit
(273.2(f)(3)(ii)). `facts_without_effect` then lists what was not counted (#144). The
[notice](snap-notice.md) names it and asks for proof, because it could count later, and the result
page shows it. It is empty when nothing was left out this way. A disqualification is never in it: the
whole household reads the notice.

### A disqualification that is not verified

A match in the disqualification records is only a lead. The State has to verify it before anyone
loses anything over it, and the household gets the chance to contest it (273.2(f)(11)(ii), (iii)).
A warrant and a felony conviction have to be verified as well (273.11(n), 273.2(o)(3)). Until then:

- **It bars nobody,** and takes away nothing that assistance brings the household.
- **The household waits for it only if verifying it could change the benefit.** To find out, it is
  decided once more as if the disqualification was verified. With several of them, or one that
  another source contradicts, it waits without that comparison. Over the limits either way, it is
  denied at once.
- **When the 30 days are over,** the worker sends `leave_out_unverified: true`, and the household is
  decided without it (273.2(o)(4), 273.11(n)(5)). `facts_to_verify` still lists it. Once it is
  verified, decide again.
- **No amount counts it,** and the notice [doesn't mention it](snap-notice.md).
- **"Nothing found" needs no proof,** unless another source contradicts it.

**Verifying it can also help.** Say that Ana receives SSI, and that Ben's savings put the two of them
over the resource limit. Once a sanction of Ben's over the work rules is verified, he no longer
counts, and she is eligible through her SSI. So they aren't denied before that is settled, even if
`leave_out_unverified` was sent.

### A fact that another source contradicts

When another source says something else than the household, the household gets the chance to settle
it before the decision (273.2(f)(4)(iv), RICR §1.6.3(A)(1)(b)). A record is contradicted when its
verification status is `discrepant`. A worker
records that with the endpoints in [snap-answers.md](snap-answers.md).

**Neither version counts until it is settled.** Nobody is denied or left out over what the household
reported, and nobody is approved on it either. The result is `pending_verification`, and
`facts_to_verify` lists the fact. This goes for every kind of record the rules read: income, bills,
resources and who owns them, immigration status, school, work and the months of the time limit, a
disability, assistance, pregnancy, birth dates, where people live, whom they eat with, and how they
are related.

**The household reads "another source has different information",** in both languages. Nothing
suggests that it said something untrue: the other source can be the one that is wrong.

**Two kinds of facts come first,** in the step "Another source has different information", because
everything else rests on them: who lives in the home and how (`lives_together`, `living_arrangement`,
`arrangement`, `eats_together`), and how old and how related they are (`birth_date`, `relationship`).
Of someone who is recorded as living elsewhere, only `lives_together` is asked.

**It holds up nothing it can't change:**
- A household over every limit is denied. Nobody is asked about a TANF-funded service: every
  household has one (C19).
- Work study doesn't matter for a student who has 20 paid hours a week.
- Nobody has to settle whose savings they are while the household is below the resource limit anyway.
- The months someone has used don't matter before the clock has run for three.
- If only one fact of the kinds that come first is open, the household is decided with every way it
  could turn out: every age, for example. If all of them give the same result, that is the decision.
  The trace has the fact as "Different information, which makes no difference".

- **Incomes, bills, resources and the answers about energy costs** (energy assistance, and whether
  heat or air conditioning is billed) are tried the same way (#153), several at once. Each amount is
  tried as reported, as nothing and as more than any limit (`BEYOND_ANY_LIMIT`, $10,000,000). What a
  household gets only goes one way as an amount grows, so if those agree, no amount in between
  differs. An income is tried as every kind of income too, because it could turn out to be SSI, say.
  Up to 64 combinations are tried (`MOST_WAYS`), or 3 beside a single fact of the kinds that come
  first; one income alone takes 41. A medical bill of someone under 60, for example, or the rent of someone
  who already gets the most, no longer holds anything up. Each is listed in the same step.

- **Everything else about a person and the household** is tried too (#204): an immigration status
  or a permanent resident's conditions (as someone who can take part and as someone who can't), a
  Social Security number (every answer), a disqualification (none, and each kind), school (not
  enrolled, and each load at each level with and without a student exemption), the answers about
  work (exempt from everything, exempt only from the time limit, and out over it), pregnancy, RI
  Works (either way), a disability benefit (every kind), a disability finding (none, and every source
  at its highest rating), and the answers about the household (every combination). A status or the
  answers about school and work stand for what they can decide, because what decides the rest is
  closed. Two or more facts of the kinds that come first are tried together too.

It still waits with more combinations than the limits above, and over the hours of a job: those are
added to other hours, and their pay is set against a floor, so where they make a difference depends
on the rest.

**An income can decide who takes part.** Of someone who is out over the time limit, as a student or
as a permanent resident without a condition, a contradicted income is settled first. It could turn
out to be wages, unemployment compensation or SSI, which can let them in.

**Different information doesn't take away expedited service.** Whether the household is entitled to it
goes by what was reported, even if what the other source says would take that away
(273.2(i)(4)(i)(B)). If nobody could take part as reported, there is nothing to screen. Once the
applicant's identity is verified, the decision doesn't wait for the contradicted facts either
([below](#expedited-service-before-everything-is-verified)).

**A record is in doubt as a whole.** The contradiction isn't tied to one of its answers, so every
answer on the record that matters is listed, except those proved since (`proved`, #155). A
`snap_work_status` row can bring several.

**Proof of each answer** (#155). On a record that holds several answers and isn't verified as a whole,
an answer in `proved` counts as verified, with its own source. Only the others wait for proof, or are
left out with `leave_out_unverified`. So a permanent resident whose status is proved, and whose
quarters of work are not, waits for the quarters alone. A decision without them says that the
quarters aren't verified, not the status.

**How a worker settles it:** `correct` the record to what turned out to be right, as verified. That
can be what the household said, what the other source said, or something else.

**When the 30 days are over,** `leave_out_unverified: true` leaves out what is in the
[table above](#deciding-without-what-is-not-verified), contradicted or not. So someone whose status is in
question doesn't take part until it is settled (RICR §1.4.2(D)(6)(b)). It can't settle who is in the
household, how old or related they are, or whether someone is a student, since none of a student's
income would count. Those keep waiting, like income and resources.

**Two contradictions must not hold up a decision:**
- **A Social Security number that SSA can't confirm.** An otherwise eligible household isn't delayed
  over it (273.2(f)(1)(v)), and the rules never wait for it.
- **An immigration status that USCIS is checking** because the State sent it Form G-845. Meanwhile
  nobody is delayed or denied over it (273.2(f)(10)(iii)). Record that status as `pending`, not as
  `discrepant`.

## Including a foster child or a boarder

A household can include a foster child, or a boarder who pays a reasonable amount, in its SNAP **if it
asks to** (273.1(b)(3)(ii), (4), RICR §1.2.6(A)(1)(a), (b)). Including someone makes the household
larger, so its limits and benefit are higher. But their income and resources count as well. So it can
help or hurt, and the household has to know that it can choose (#160).

`snap_living_situation.joins_household` holds its answer. Null means that nobody has asked. Version 1 of
the fact held `false` for that too, so a `false` from version 1 is read as null.

**If nobody has asked, the household is decided with and without them.**
- **The result is the same:** it is decided, and there is nothing to ask. The trace says so in a step
  of its own. While other answers have to come first, it says nothing yet about the choice.
- **It differs:** the result is `unknown`, and `facts_needed` has `joins_household` for each person it
  depends on. So nobody is denied, or gets less, without having been asked. `household_choices` says what
  each choice would bring.

**Nothing is asked about the person before the household wants to include them.** Until then their own
missing answers show only as an `unknown` outcome of that choice.

**With several people, every combination is tried,** up to four people. With more, or with two or more
while another source has different information about the home, it would take too long. Then the
household is asked about all of them, and `household_choices` only has nobody and everybody.

**A foster care or guardianship payment** (income type `foster_care`) counts as unearned income only
while the person it is for is a member of the household, and is left out otherwise (273.9(b)(2)(ii),
(c)(15), RICR §1.5.2(A)(2)(a)(14), §1.5.3(A)(24)) (#164). So each choice above counts it, or not,
with that person. Its record says whom it is for, besides who gets it.

**A boarder or foster child who applies** can't take part on their own. They're denied
(`SNAP-HH-BOARDER`) only if those they live with don't want to include them, or aren't on the
application. The notice says that those people can ask for it.

### Denied for what the household did not give

An application that still waits is denied only when a worker confirms that the household caused
the delay, through `POST /v1/snap/applications/{id}/deny-for-missing-proof`. It is then denied with
`SNAP-PROOF-NOT-GIVEN` if it still waits for what the household was asked for in writing, and
approved on the rest if that is enough. See [snap-clock.md](snap-clock.md#denying-for-what-the-household-did-not-give).

## Facts still needed

`facts_needed` and `facts_to_verify` are lists of `{fact, person, fact_id}`.
- **`fact`** is one of the names in `api/app/rules/programs/snap/facts.py`. The list is closed, and
  a test checks that nothing else is reported.
- **`person`** is null for a fact about the household, or about something that can have several
  owners.
- **`fact_id`** is the evidence to verify or complete. It is null when nothing is on record.

**A missing answer is never a "no".** It also never falls back on a default of the rule. Only
facts that could change the result are asked for, so they can come in rounds. Who is in the
household and each member's birth date come first, and the rest after that. An answer can raise
another question: someone in college is asked about work-study, for example. Nothing more is asked
about someone who is already known not to be able to take part.

**What has to be verified,** and only where it counts: income, resources, the facts in the table
above and a disqualification. Anything else is verified only if
[another source contradicts it](#a-fact-that-another-source-contradicts).

### Where each one is recorded

Workers record them with the endpoints in [snap-answers.md](snap-answers.md), and each open fact of a
decision says which request settles it. Code goes through the evidence services, with a date valid on
the application date, or the determination won't see them. `api/app/demo.py` is an example: it records
them for the decisions that `make demo` shows. To verify a fact, `correct` it with a verified
provenance.

| Fact | Recorded as |
|---|---|
| `birth_date` | The person's demographics |
| `living_arrangement` | A stay in a facility or, without one, the home residence's `living_arrangement`. `snap_living_situation.place` outweighs both. Use it for a kind of place that may or may not be an institution |
| `homeless` | The applicant's home residence, as its `living_arrangement`: `homeless` (also for up to 90 days in someone else's home, 7 CFR 271.2) or `shelter`. Asked when no home residence is on record and the household pays anything for shelter: the homeless shelter deduction can then be larger than the excess shelter deduction |
| `arrangement`, `pays_reasonable_board`, `joins_household` | `snap_living_situation` (version 2). `pays_reasonable_board` is asked of boarders only |
| `lives_together`, `eats_together` | Membership in the applicant's living group or meal group, only ever to verify |
| `relationship` | The relationship row of the person and the applicant, or someone else in the home, only ever to verify |
| `disqualifications` | `snap_disqualification`; an empty list means checked and not disqualified. Record a match as `pending` with its kind. Once it is settled, `correct` it: verified, or an empty list |
| `ssn` | The number, as an encrypted identifier; or `ssn_status`. `applied` and `good_cause` have to be verified |
| `immigration_status`, `work_quarters` | `immigration_status`. `immigration_status_declined` says the household chose not to give or document it: unless a verified status is on record, the person can't take part, their income counts as for any ineligible noncitizen, and nothing is asked (`SNAP-STATUS-NOT-GIVEN`). A status recorded later ends the decline |
| `qualified_since` | The grant date on `immigration_status`, or `immigration_history` |
| `earlier_statuses`, `exempt_groups`, `military_connection`, `lawfully_residing_on_august_22_1996` | `immigration_history` |
| `disability_benefit`, `reported_disabled` | `disability_benefit`; `none` means asked and receives none. Asked of someone who reported a disability or a doctor's statement, or whose finding is about to be left out. Someone from 18 to 59 with Social Security, veterans' benefits or a pension is asked too, since it can be paid for a disability. From 60 on, only if it could let them take part |
| `disability_finding`, `receives_ssi` | The `disability` or SSI `income` row, verified |
| `enrolled_half_time`, `in_elementary_or_high_school`, `in_school_or_training_half_time`, `work_study`, `on_the_job_training`, `training_program_placement`, `adequate_child_care` | `student_status` (version 2) |
| `weekly_work_hours`, `hours_per_week` | Hours on the income or its job, or `snap_work_status.weekly_hours`. To verify them, verify the row they are on |
| `unfit`, `pregnant`, `indian`, `waived_area`, `workfare`, `unpaid_work_hours`, `work_program_hours`, `complying_with_tanf_work`, `cares_for_incapacitated`, `unemployment_compensation`, `treatment_program`, `countable_months_used`, `worked_80_hours_in_30_days`, `lost_regaining_work` | `snap_work_status`. `pregnancy` counts too. Lost work comes with `extension_months`, an empty list for none |
| `identity` | `identity`, about the applicant. Asked only of a household entitled to expedited service |
| `interview` | `snap_interview`, about the applicant, one record for each interview of this application. See [The interview](#the-interview) |
| `receives_tanf` | `ri_works_coverage`, for each person. The grant itself is an income of the person it is paid to, which doesn't say whom it covers |
| `tanf_funded_service`, `migrant_or_seasonal_farmworker`, `destitute_migrant`, `average_expenses` | `snap_household`, about the applicant |
| `energy_assistance_received` | `energy_assistance`, about the applicant |
| `heating_or_cooling_billed` | `heating_or_cooling`, about the applicant. Asked when there is an electric bill and no heating bill |
| `income`, `expense`, `resource`, `resource_ownership` | The row itself, verified |
| `business_expenses` | The income row |
| `weekly_earnings`, `monthly_amount`, `utility_kind`, `medical_expense_is_for` | Correct the row: a monthly amount, the kind of bill, whose bill it is |
| `resource_use` | The resource row: what it is used for (`use`) and, for a vehicle, whether it is licensed (`licensed`). Asked of other property, trusts, annuities, burial funds, anything else, and vehicles beyond those left out for the adults (#183) |

**Sensitive places and programs are never named.** `exempt_facility` covers treatment centers,
shelters and group homes, and `other_exemption` covers treatment programs, without saying which.
When someone is staying in such a place, the determination asks about it without naming the kind.

## What is read

- **Facts true on the application date, as known now.** "Now" is when the transaction began, and it
  is stored as `evidence_as_of`. A change that starts later is for a later determination.
- **The latest answer counts** when the same registered fact was recorded more than once. Every
  disability benefit counts.
- **Answers recorded together are verified together.** Verifying a `snap_work_status` row verifies
  every answer in it.
- **Placeholders are not answers.** A `military_connection` of `false` or empty on the status
  record reaches the rule as unknown; only SNAP's own answers say no (see [snap-application.md](snap-application.md)). Two placeholders about resources do
  count as they stand: nothing owed, and full access. So **whoever verifies a resource has to
  confirm what is owed on it and whether the owner can get at it**.
- **People are called by their person id,** in the input and the trace alike. No name, Social
  Security number or client `ref` is copied, only whether a number is on record.
- **Federal tax information is never read.** A decision that used it could be read only with FTI
  access and would get no notice ([determinations.md](determinations.md#federal-tax-information), #88).
- **One decision at a time.** A second request for the same application is refused instead of
  waiting, because recorded time is when a transaction began.

**Audit.** The determination is recorded as about everyone on the application and everyone who had
joined by the month decided ([snap-changes.md](snap-changes.md#someone-who-joins-or-leaves)), with the classes
`pii` and `phi`. Both endpoints record a disclosure. `determine` does so before its commit, so
nothing is saved if that fails. The log has only the application and determination ids.

## The interview

A household is certified only once it has been interviewed, when it applies and when it applies
again (7 CFR 273.2(e)(1), 273.14(b)(3); RICR §1.3.4(A), §1.7(D)(1); #45). A decision that would
approve it, or would wait only for proof, waits for the interview too: `interview`, about the
applicant, is among `facts_needed`, and `answer_with` names the request `interview`
([snap-answers.md](snap-answers.md)).

- **Recorded by the worker.** `POST /v1/snap/applications/{id}/interview` (`evidence:record`)
  records one interview: `outcome` `held` or `missed`, its day `on` (on or after the day of
  application, never later than today) and `method`: `telephone` (RI's default, §1.3.4(A)(4)),
  `in_person` or `home`. Each is a record of its own, `snap_interview` about the applicant, kept
  with the application from the day it was filed; `version` corrects one recorded wrong. It is the
  worker's own record, verified, so it takes no proof (`answers_conflict` with any).
- **What the rule reads.** `SnapEligibilityFacts.interview`: the day of the latest one held, the
  latest one missed since, and whether the period a recertification renews was ESAP's. Decisions
  made before #45 have no `interview` and decide as before, so they replay the same.
- **Only before certification.** A later month of a period the household is certified for doesn't
  wait for one, nor does a denial on what is on record.
- **Expedited service doesn't wait for it** (273.2(i)(3)(iii): "unless the household cannot be
  reached"; RICR §1.3.9(C)). The interview stays in `facts_needed`, shown beside the decision, for
  the full period.
- **ESAP.** A household whose last certification period was ESAP's is recertified without an
  interview (RICR §1.24.4(A)), unless it would be denied: then the decision waits until an
  interview was tried, held or missed (§1.24.4(A)(3)(a)).
- **A missed interview** ([snap-clock.md](snap-clock.md#a-missed-interview)): the notice of
  missed interview, the household's delay once it was told and did not get in touch (recorded as
  `outcome` `contacted`), the denial once day 60 is over (`interview_missed`, `SNAP-INTERVIEW-MISSED`), and the
  month of application it costs (`late_on_day_30`).
- **For the worker to judge:** §1.24.4(A)(1), (2) and (4) (an ESAP household that asks for an
  interview, information that is questionable, RI Works).

## Expedited service before everything is verified

A household entitled to expedited service has to get its benefits within seven days. Only one thing
has to be verified before that: **who the applicant is** (273.2(i)(4)(i)(A), RICR §1.3.9(D)(1)).
Nothing else may delay them "solely because" it isn't verified.

**When it applies.** All of these have to be so:
- the decision would otherwise be `pending_verification`, or `unknown` only for a missing Social
  Security number (273.2(i)(4)(i)(B), RICR §1.3.9(D)(2));
- the household is entitled to expedited service by what it reported;
- by what it reported, something would be paid for those months. Under $10 isn't paid for the first
  month (273.10(e)(2)(ii)(B)), so someone who applied by the 15th may have nothing to get sooner;
- the applicant's identity is on record and verified (the fact `identity`);
- it doesn't still owe proof from an earlier expedited certification.

**What it brings.** A `pass` on what was reported, also where another source has different
information. It is certified for the month of application only, or also for the next one if it
applied after the 15th (RICR §1.3.9(F)(4)). `postponed_proof_due_by` is 30 days after the application
(RICR §1.3.9(D)(5)(a)). `facts_to_verify` and `facts_needed` still list everything open, and
`leave_out_unverified` makes no difference, because nothing has to be left out.

**What stops it:**
- **Any other missing answer.** Nobody has answered it, so there is nothing to go by.
- **An identity that isn't verified.** `identity` is then listed as needed or to verify, so that a
  worker sees what would bring the benefits sooner. It isn't asked of other households.
- **Proof still owed** (273.2(i)(4)(iv), RICR §1.3.9(G)(1)). The service looks at the earlier
  decisions on other applications of the same applicant, also under a record that was merged into
  theirs. The last approval that postponed proof counts until that application was decided again on
  proof, or the household was certified normally since. Decisions made in DEMO MODE count only there.
- **A household that is still certified** (273.2(i)(4)(iv): "shall not apply at recertification if a
  household reapplies before the end of its current certification period"; RICR §1.3.9(B)(1)). The
  service finds, in the same way, the certification period that the decisions on an earlier
  application give on the new application date, as they stand: after a termination that took effect,
  none. It is the input `certified_until`. Then nobody screens the household for expedited service,
  and the explanation says why.

**A possible disqualification bars nobody meanwhile,** as [always](#a-disqualification-that-is-not-verified).

**Afterwards** a worker records the proof and decides again. The household then gets the usual
certification period, or a denial. Without the proof, its eligibility simply ends with the short
period.

## Interpretations to confirm

The sources leave these open, or the rules go a step beyond their words. A policy reviewer should
confirm each one ([instructions](../review/README.md)).

| Question | What the rules do | Sources |
|---|---|---|
| Do resources need proof before certification? | Yes, every resource that counts | RICR §1.5.5(C)(1) names documents as the primary source. 273.2(f)(2) asks for proof only of what is questionable |
| Does a contradiction hold up the decision when it can't change it? | No. The household is decided, and nothing is asked. A few still wait ([which](#a-fact-that-another-source-contradicts)) | 273.2(f)(4)(iv) gives the household the chance to settle a discrepancy "prior to a determination of eligibility or benefits". Read strictly, that is for every discrepancy, and everyone waits |
| Does a contradiction take away expedited service? | No, it goes by what the household reported. Once the fact is settled, it goes by that | 273.2(i)(4)(i)(B) says that benefits "shall not be delayed" beyond the deadline "solely because" eligibility factors weren't verified. No source speaks of contradicted ones. Read strictly, the household could be screened only once it is settled |
| Do expedited benefits wait for what another source contradicts? | No, like anything else that isn't verified | 273.2(i)(4)(i)(B) covers "all other factors required by 273.2(f)", and settling a discrepancy is 273.2(f)(4)(iv). No source says so outright |
| How long is a household certified when proof is postponed? | One month, or two if it applied after the 15th | RICR §1.3.9(F)(4). 273.2(i)(4)(iii) also allows a normal period in which benefits stop until the proof is in, and RICR §1.3.9(F)(2) and (4)(a) speak of one |
| Who still owes postponed proof? | The household of the person who applied then, if they apply again | 273.2(i)(4)(iv) speaks of "the household". If someone else in it applies, the rules don't notice |
| Until when may someone take part without a Social Security number? | Through the first full month, the month after the application, after expedited service. A baby until six months after the month of birth, or the end of the certification period if that is later. The number has its own date in the notice | 273.2(i)(4)(i)(B) and RICR §1.3.9(D)(2) ask for it before the second full month, also after a one-month period: its deadline is its own, not that of the postponed verification in 273.2(i)(4)(iii)(A). 273.6(b)(4) for newborns. What is left open is C21 in [snap-review.md](snap-review.md) (#185) |
| Does a household have to apply again after the short period? | Not if everything is verified within 30 days of the application | 273.2(i)(4)(iii)(A), (B): it must "reapply and satisfy all verification requirements which were postponed or be certified under normal processing standards" |
| What counts until a contradiction is settled, once the 30 days are over? | The person, bill or disability is left out, as if nothing had been verified. What can't be left out keeps waiting | RICR §1.4.2(D)(6)(b) says so for a noncitizen's status. For the rest no source names a deadline |
| Can a contradicted bill or resource turn out to be something else altogether? | Not for the rules: a contradiction is taken to be about the amount, the owner or whether it exists. So nobody is asked about a contradicted home or first car, which never counts. An income can turn out to be of another kind if that could let someone take part | 273.2(f)(4)(iv) speaks of any statement that is contradicted. Read strictly, a home about which another source says something else is settled first as well |
| Is something settled first that is recorded as someone else's, who isn't in the SNAP household? | No. An income or savings of a housemate who eats separately isn't looked at, even if another source has different information about it | 273.2(f)(4)(iv) is about what the household said. Read strictly, the other source could mean that it belongs to the household, and that is settled first as well |
| Is a household over the limits asked about an RI Works grant of someone outside the SNAP household? | Yes, whether it covers them too, if that decides. It can be someone who lives with them and eats separately, or someone on the application who lives elsewhere. The same if only another source knows of a grant | 273.2(j)(2)(i) and RICR §1.5.1(A)(1) go by who receives assistance, not by who is paid. Read strictly, a grant outside the SNAP household doesn't count, and the household is denied at once |
| Whose disqualification records are checked? | Every household member's, children included | 273.16(i)(4)(i). States may exempt minors |
| Can a household be decided without a match for an intentional violation, or a work sanction, that nobody could verify in time? | Yes, as with a felony or a warrant | 273.2(o)(4) and 273.11(n)(5) say so for those two. 273.2(f)(11)(ii) allows no adverse action on an unverified match and names no deadline for verifying it |
| Is a household denied on time if verifying a disqualification could make it eligible? | No, it waits, as for a bill that could help | 273.2(o)(4) and 273.11(n)(5) say that the State "shall process the application without consideration" of an unverified felony or warrant. Read strictly, that is a denial. For those two it only matters when the person can't take part for another reason as well: their income and bills would then count in full (273.11(c)(1)) |
| From when is a household paid after a delay it caused? | From the first of the next month, in full, and its certification period starts then | 273.2(h)(2)(ii): "only from the month following the month of application". RICR §1.3.8(C)(1)(d): "from the date the household provides the required documentation", which can give less, and a State can't give less than the federal rule. 273.10(f): the period starts with "the first month for which the household is eligible to participate" (#132) |
| When was the household late on day 30? | Only for what it was asked for in writing and due before day 30, still open in the last decision by day 30, and that the records show came after day 30 or hasn't come: proof by the day it was seen (`verified_on`), an answer by the day it was given. Not when that decision could have gone on without it, and not when anything is unclear | RICR §1.3.8(B)(1)(c), 273.2(h)(1)(i). A worker who records proof late with the day it came keeps the month for the household ([snap-clock.md](snap-clock.md#the-month-of-application-after-the-households-delay)) |
| Does a match hold up the decision if the person can't take part for another reason? | Yes, if it could change the benefit | Only a disqualified person's income and bills count in full (273.11(c)(1), (2), (d)(1)) |
| When several reasons bar a person, which one decides how their income counts? | The first known, in the order disqualified, immigration status, SSN, time limit, student. The others aren't asked about | 273.11(c) and (d) say how each counts, not which comes first |
| How is the income of several ineligible members shared? | Divided among everyone, and the shares of **all** of them are left out | 273.11(c)(2)(ii), RICR §1.5.6(A)(1)(a). Wisconsin and Santa Clara County publish [worked](https://www.emhandbooks.wisconsin.gov/fsh/policy_files/4/47/4.7.5.htm) [examples](https://stgenssa.sccgov.org/debs/program_handbooks/calfresh/assets/CalFresh/ExcludedNHMembers/Examples.htm) |
| May excluding a member raise the allotment? | **Not applied.** RICR says no household's may be increased this way | RICR §1.5.6(A)(1)(c), for any excluded member. 273.11(c)(1)(ii)(D) has it only for those whose income counts in full |
| Which disqualifications keep the household from being categorically eligible? | Any member's, but over a work requirement only the head of household's | 273.2(j)(2)(vii)(A), (C), (D). RICR §1.5.1(G) leaves out fleeing felons and felons not complying with their sentence |
| Does the net income test apply to a household with a TANF-funded service? | No, for any size (D2 and C10 in the [checklist](snap-review.md), #152). A household of three or more whose benefit comes to nothing still gets none (RICR §1.5.1(A)(7)(b)(1)) | RICR §1.15(A)(6) and (E)(1) compare net income with the limit. §1.5.1(A)(7)(b) pays whatever the benefit calculation gives. 273.9(a), 273.2(j)(2)(xi)(B) and [FNS Handbook 310](https://snapqcs.fns.usda.gov/Welcome/Doc/FNS310Handbook.pdf) §1061.3 say that no categorically eligible household has to meet it |
| Who is the head of household? | The applicant | RICR §1.2.7 and 273.1(d) let a family choose a parent, or else name the main earner. Here it matters only for the row above |
| Does Rhode Island have areas where the time limit is waived? | Asked for each person it matters to | No source found |
| Does an approval wait for the household to say whether it includes a foster child or boarder? | Yes, if that changes the benefit or who gets it | 273.1(b)(3)(ii), (4) and RICR §1.2.6 only say that they take part at its request. Nothing says that it has to be told, or when |
| Whose request includes a boarder when nobody said whose meals they share? | The applicant's household's | 273.1(b)(3)(ii), (4) speak of the household that provides the board or foster care |
| Where does another household member live when nobody has said? | With the applicant. Someone recorded in an institution is in nobody's household, and their income doesn't count | 273.1(b)(7)(vi), 273.11(d)(1), RICR §1.2.8(A) |
| What can be left out until it is verified? | The facts in [the table above](#deciding-without-what-is-not-verified), all at once | 273.2(f)(3)(ii) and RICR §1.5.7(C)(4)(a) speak of one expense, RICR §1.4.2(D)(6)(b) of a noncitizen. The rules treat a disability and the time limit alike |
| When is pay rounded that doesn't come monthly? | After it is turned into a monthly amount | RICR §1.15(C)(2) says so for weekly earnings. For the rest, (C)(1) says only that each entry is rounded |
| How do weekly bills become monthly? | Like weekly income, times 4.3333 | 273.10(d)(5) refers to (c)(2). RICR §1.6.8(C)(5) names the factor for income only |
| Is a finding of disability by Social Security enough? | Yes, once verified, whether or not benefits are paid | 271.2 and 273.2(f)(1)(viii)(A)(1) go by receiving them, RICR §1.4.11(A)(2) also by being certified to (C14 in the checklist) |
| Is one more licensed vehicle per adult exempt from the equity test? | Yes, besides the vehicles left out per adult: one more licensed vehicle for each adult counts only for its value over $4,650 (#183). The stricter reading counts the vehicles left out against it, so that two adults with three cars would have the third tested for equity | RICR §1.5.5(M)(4)(a)(2) and its table say "regardless of the use"; (D)(1)(d)(1)(AA) leaves out one per adult, at most two. 273.8(f)(2)(ii) has the exemption, (f)(4) lets a State use its TANF vehicle rules |
| Is a funeral agreement left out? | One for each member, whatever it is worth | 273.8(e)(2). RICR §1.5.5 doesn't mention funeral agreements |
| Is land that would sell for $1,500 or less left out? | Yes, as a vehicle would be | RICR §1.5.5(H)(6) leaves out any resource but financial instruments whose sale brings no significant return. The rules apply it to land and vehicles only, whose value is known |
| Is a student in higher education who meets no exemption still exempt from the work rules and the time limit? | Yes | RICR §1.11.1(A)(9)(a). 273.7(b)(1)(viii) exempts only students who meet 273.5 (C16 in the checklist) |
| What stays of a disqualified elderly or disabled member's deductions? | Their medical costs, shelter costs above the cap, and the utility allowance that energy assistance brings. The income and resource limits go by who can take part | 273.11(c)(1)(i) and RICR §1.5.6(A)(1)(b)(1)(AA) say that the deductions continue. Neither names the cap |
| When does an ineligible member have "no income of their own"? | When all they have is the family's RI Works grant, or income that doesn't count. Then neither the grant nor the bills they pay are divided | RICR §1.5.6(A)(1)(a)(2)(BB), (3)(EE) |
| Do a child's earnings count if the child is in school less than half time? | No, at any hours, and GED classes count as school (#152) | RICR §1.5.3(A)(14) asks for half time. 273.9(c)(7) doesn't, and covers GED classes (C15 in the checklist) |
| Does a household whose members all receive SSI or RI Works have to give Social Security numbers? | No. They count as given | 273.2(j)(2)(v) and RICR §1.5.1(E)(1)(c) deem the number given. That could also mean that only its proof is waived |
| Must the hours behind other work exemptions be verified? | No, only those that lift the time limit. Pay has to be verified in any case | 273.2(f)(1)(xiv)(A) |
| Do hours of unpaid work, or work for goods or services, count toward the 20 a week? | Yes, once verified, for the time limit only. Students and work registration go by paid work | 273.24(a)(2)(ii), (iii), RICR §1.11.9(D). The State sets the standard for verifying unpaid work; none was found |
| Which costs bring a homeless household the homeless shelter deduction? | Any shelter cost, so utilities or a telephone are enough. It comes off income after the other deductions, unless the excess shelter deduction is larger (C1 in the checklist, #152) | 7 U.S.C. 2014(e)(6)(D), 273.9(d)(6)(i), 273.10(e)(1)(i)(G); RICR §1.5.7(A)(6)(e)(1)(AA)(i), (DD) calls it an estimate of shelter costs |
| Does the cash of a member on SSI or RI Works count toward the $100 for expedited service? | No (C12 in the checklist, #152) | RICR §1.5.5(D)(1)(a)(1) exempts it "for SNAP purposes"; §1.3.9(A)(1), (D)(4) refer to 1.5.5. 273.2(i)(1)(i) names no exception |
| Does energy assistance at an earlier address bring the utility allowance? | Yes, still only to a household with an elderly or disabled member (C18 in the checklist, #152) | 273.9(d)(6)(iii)(D)(3): "regardless of changes in residence or address". RICR §1.5.7(C)(1)(a) says at the current address |
| Do guardianship payments count like foster care payments? | Yes: only for a member of the household | RICR §1.5.2(A)(2)(a)(14) and §1.5.3(A)(24) name both. 7 CFR 273.9 speaks only of foster care payments, (c)(15) of "governmental" ones |
| Does a payment for someone in the household who can't be a member count? | No, like the income of someone who isn't one (an ineligible student, say) | 273.9(b)(2)(ii) counts payments for those "considered members of the household". Read otherwise, it would count for anybody the household includes |
| Who is responsible for the care of a child? | Their parents in the household or, without one, an adult with parental control, as far as the relationships on record say | 273.5(b)(8) to (10), 273.7(b)(1)(iv) |

## Limits

- **After a pass:** a later determination that gives less or nothing changes eligibility only once its
  notice is recorded as given (273.13): [snap-changes.md](snap-changes.md).
- **Expedited service before everything is verified** leaves out four things: the longer time that
  migrants have for proof from outside the State (RICR §1.3.9(F)(3)), the applicant's work
  registration (RICR §1.3.9(E)) and the identity of an authorized representative (273.2(f)(1)(vii)).
- **A recertification**, filed while the household is still certified, gets no expedited service
  (#186), is decided for the month after the period, in full, and continues the same case
  ([snap-recertification.md](snap-recertification.md), #45). Filed after the period has expired,
  RI treats it as a new initial application with no link to the one before it
  (218-RICR-20-00-1 §1.7(A)(2), [case.md](case.md)).
- **What something is used for** is one answer for each resource. A use the rules don't name, such
  as a vehicle out of use during a time without work (RICR §1.5.5(D)(1)(d)(1)(BB)(v)), or the costs
  of selling something, is left to the worker to judge as "none" or as the closest use.
- **Good cause for having no Social Security number** can't be extended by showing it again, as RICR
  §1.4.12(C)(5) allows.
- **Farm losses** are not offset against other income, and General Public Assistance is not an
  income kind of its own.
- **Replay** notices a changed rule, but not a changed helper function the rules call. The trace
  is still compared in full.

### Not covered yet

The rules decide as if these provisions did not exist. Until they are covered, a worker has to
see to them, often by recording the right monthly amount.

| Area | Provision |
|---|---|
| Household | Someone 60 or older who can't prepare meals can be a household of their own (273.1(b)(2), RICR §1.2.3) |
| Household | People applying from an institution before their release (273.11(i), RICR §1.2.9, §1.4.10) |
| Members | A newborn's number can wait up to six months (273.6(b)(4)) |
| Members | The extension after losing qualifying work is given once in three years, even across two clocks (273.24(e), RICR §1.11.9(G)(2)(a)) |
| Members | What else three disability benefits ask for: Medicare eligibility or SSI's criteria for a railroad annuity, and a disability considered permanent for a government disability retirement and for a veteran's survivor (271.2, RICR §1.4.11(A)(5), (7) to (9)). `disability_benefit` doesn't say |
| Assistance | SSI that is suspended or being recouped still counts as receiving it (RICR §1.5.1(A)(4)). For RI Works, record `ri_works_coverage`: nobody is asked unless a grant is on record for someone on the application, or another source knows of one |
| Assistance | With RI Works or SSI pending, a denial waits until day 30 (273.2(j)(1)(iv), RICR §1.5.1(I)(1)(a)) |
| Assistance | In a household with a TANF-funded service, what a member disqualified over a work requirement owns still counts (RICR §1.5.1(J)(1)(d)(1)) |
| Income | Changes expected during the period, and income starting or stopping mid-month (273.10(a)(3), (c)(1), RICR §1.6.8(C)(1), §1.15.1(B)) |
| Income | Contract or school-year pay spread over 12 months (273.10(c)(3)(ii), RICR §1.4.6) |
| Income | A destitute farmworker household's first month (273.10(e)(3)(iv), RICR §1.3.9(H)(4)(a)), and full benefits for one certified within the past month (RICR §1.15.1(A)(1)(c)(3)) |
| Income | Earnings of a student who turns 18 (273.10(e)(2)(i)(E)) |
| Income | Gains from selling business equipment (273.9(b)(1)(ii), RICR §1.5.4(B)(2)), and rent as earned income for a member managing the property 20 hours a week (RICR §1.5.4(A)(1)) |
| Income | Payments from boarders, roomers and ineligible students (RICR §1.2.6(A)(2)(a), §1.5.6(C)(2)) |
| Income | Money withheld to repay an overpayment, and child support an RI Works family hands over (273.9(b)(5), RICR §1.5.3(A)(22), (23)) |
| Income | Excluded income with no kind of its own: loans, school aid, reimbursements, small irregular amounts and others (273.9(c)(2) to (6), (12), (15), (16), (20)). As `other` it counts |
| Expenses | Bills someone else pays, and care given by a household member (RICR §1.5.7(A)(2)) |
| Expenses | The estimate for a homeless household that gets free shelter all month (RICR §1.5.7(A)(6)(e)(1)(AA)) |
| Expenses | Whether dependent care is needed for work, training or school (RICR §1.5.7(A)(6)(d)(1)) |
| Expenses | Child support above what is legally owed, or paid to someone in the household (273.9(c)(17), RICR §1.5.3(A)(7)) |
| Expenses | A home the household is temporarily away from (RICR §1.5.7(D)), phone service above the allowance (RICR §1.5.7(C)(1)(c)(1)), and medical costs of a former member or an attendant's meals (RICR §1.5.7(A)(6)(c)(4)(BB), (KK)) |
| Resources | Lump sums in the month received (RICR §1.5.5(L)(2)), and excluded money kept in an account (RICR §1.5.5(G)(1), (I)(1)) |
| Benefits | When one RI Works grant covers the whole household, its certification ends with the RI Works redetermination (RICR §1.8.1(A)(1)) |
