# Recording answers and proof after a SNAP application is filed

Issue #124 (the API). Code: `api/app/routes/snap_answers.py`, `api/app/schemas/snap_answers.py`
(the contract), `api/app/services/snap_answers.py` (writing), `api/app/services/snap_records.py`
(what is on record) and `api/app/services/snap_open_facts.py` (where each open fact is settled).
Tests: `api/tests/test_snap_answers*.py`.

A decision lists what nobody has answered (`facts_needed`) and what still has to be verified
(`facts_to_verify`). These endpoints record both. Afterwards the worker decides again with the
existing `POST …/determine` ([snap-determination.md](snap-determination.md)). Recording never
decides anything by itself.

**Where there is a choice, it protects the household:**
- Doubt is never recorded as a "no", and an answer that helps is as easy to record as any other.
- What the household has proved stays proved when it says something more.
- A match, a contradiction or a fact that is ruled out keeps the source it rests on, and since when.

## From an open fact to the request that settles it

Each entry of `facts_needed` and `facts_to_verify` in a determination has three more fields, besides
`fact`, `person` and `fact_id`:

```json
{
  "fact": "unfit", "person": "<person id>", "fact_id": "<record id>",
  "answer_with": [{"request": "work-status", "person_id": "<person id>", "record_id": "<record id>"}],
  "record_actions": ["verify", "contradict"],
  "not_recordable_yet": false
}
```

- **`answer_with`**: the requests that can record or correct the answer, the usual one first.
  - `person_id` is null for a request about the household, and `record_id` is null when there is no
    record to correct yet.
  - `fact_id` is not always the record that holds the answer: whether bills are averaged is asked
    because of a bill, for example, but answered for the household. So use `answer_with`.
- **`record_actions`**: what can be done with the record `fact_id` as it is. Empty without one.
  `answer_with` can be empty too, when only these settle it: a contradicted stay is either verified or
  ruled out.
- **`not_recordable_yet`**: true for an open fact that nothing can record yet. Both lists are then
  empty. Since #183 there is none.

`GET …/records` has the same names, with the values to fill a form with.

## Endpoints

All of them start with `/v1/snap/applications/{application_id}` and need the permission
`evidence:record`.

### What is on record

`GET /records` returns `{"records": [Record, …], "latest_determination_id": "…"}`.

- `records` is what a decision would read: true on the application date, as known now. With
  `?on=YYYY-MM-DD`, true on that day instead, such as the first day of a later month. Someone who
  joined later ([snap-changes.md](snap-changes.md#someone-who-joins-or-leaves)) is only there on or
  after the day they joined.
- `latest_determination_id` is the latest SNAP decision on this application, or null. It is only the
  id, with no outcome. Everyone with `evidence:record` also has `determination:read`.

```json
{
  "record_id": "…", "version": "…", "kind": "work-status", "person_id": "…",
  "answers": {"unfit": true, "weekly_hours": null, "…": null},
  "source": "self_attested", "reported_on": "2026-11-04", "verification": "unverified",
  "without_proof": [], "proved": [], "contradicted_by": null, "contradicted_on": null,
  "valid_from": "2026-11-04", "valid_to": null, "counts": true,
  "actions": ["answer", "verify", "contradict"]
}
```

- **`record_id`** is the `fact_id` of the determination. It stays the same when the record is
  corrected. **`version`** changes every time. A resource's `version` covers its owners as well: it
  changes when one of them does.
- **`kind`** is the name of the request that corrects it, or one of `stay`, `disability-finding`,
  `pregnancy`, `job` and `resource-ownership`, which have no request of their own.
- **`answers`** has the fields of that request. `null` means that nobody has answered, or that the
  record can't tell ([Limits](#limits-and-out-of-scope)). The kinds
  without a request, and a Social Security number, have these:

  | `kind` | `answers` |
  |---|---|
  | `stay`, `pregnancy` | `{}`. Never what kind of place it is, or its name |
  | `disability-finding` | `{"determined_by"}` |
  | `job` | `{"hours_per_week"}` |
  | `resource-ownership` | `{"resource_id", "share", "can_access"}`. `resource_id` is the `record_id` of the resource |
  | `ssn`, with a number on file | `{"on_file": true, "status": null}`. Never the number or a part of it |
  | `ssn`, without one | `{"on_file": false, "status": "applied"}`, for example |
- **`without_proof`** names the answers on a verified record that were not proved, because a decision
  takes them on the household's word. **`proved`** names those on a record that is not verified yet
  that are proved already. It waits for the others. On a contradicted record these are the ones that
  were proved since.
- **`counts`** is false for a change after the application date. `GET /records` leaves those out.
- **`person_id`** is null for a record about the household and for a resource. No names are given.
  `GET /v1/snap/applications/{application_id}` has them.

### Recording an answer

Each kind of answer has its own typed request. There is no request that sets any field by name.

| Request (`POST`) | `answers` |
|---|---|
| `/people/{person_id}/identity` | `confirmed` (only `true`). `source` says how it was shown. Any document that reasonably shows it will do, or else a collateral contact (7 CFR 273.2(f)(1)(vii)) |
| `/people/{person_id}/birth-date` | `birth_date` |
| `/people/{person_id}/home` | `living_arrangement`: `private_residence` or `homeless`; `address`: `{line1, line2, city, state, zip5}`, needed for a home unless one is on record |
| `/people/{person_id}/living-situation` | `arrangement`: `none`, `boarder`, `foster`, `roomer`, `live_in_attendant`, `commercial_boarding_house`; `pays_reasonable_board`; `joins_household`; `place`: `home`, `institution`, `exempt_facility` |
| `/people/{person_id}/lives-together` | `together`: whether they live in the applicant's home |
| `/people/{person_id}/eats-together` | `together`: whether they buy and prepare food with the applicant |
| `/people/{person_id}/ssn` | Either `number`, or `status`: `applied`, `good_cause`, `refused` |
| `/people/{person_id}/immigration-status` | `status`, `granted_on`, `prior_status`, `qualifying_quarters`, `military_connection` (only `true`) |
| `/people/{person_id}/immigration-history` | `earlier_statuses`, `qualified_since` (a date, or `"none"`), `groups`, `military_connection`, `lawfully_residing_on_august_22_1996` |
| `/people/{person_id}/disability-benefits` | `benefit`: one of them, or `none` |
| `/people/{person_id}/disqualifications` | `disqualifications`: every match, or an empty list |
| `/people/{person_id}/student-status` | `enrollment`, `level`, `work_study`, `on_the_job_training`, `training_program_placement`, `adequate_child_care` |
| `/people/{person_id}/work-status` | `unfit`, `pregnant`, `complying_with_ri_works`, `cares_for_incapacitated`, `unemployment_claim`, `other_exemption`, `weekly_hours`, `unpaid_hours`, `program_hours`, `workfare`, `indian`, `waived_area`, `countable_months`, `worked_80_hours_in_30_days`, `lost_regaining_work`, `extension_months` |
| `/people/{person_id}/ri-works-coverage` | `covered` |
| `/people/{person_id}/status-declined` | `declined: true`: the household chose not to give or document the person's citizenship or immigration status (7 CFR 273.4(b)(2)). Refused (`answers_conflict`) beside a verified status. Recording a status ends it |
| `/household` | `tanf_funded_service`, `farmworker`, `destitute`, `average_expenses` |
| `/energy-assistance` | `received` |
| `/heating-or-cooling` | `billed` |
| `/interview` | `outcome` (`held`, `missed`, or `contacted`: the household got in touch after missing one), `on`, `method` (`telephone`, `in_person`, `home`; none for `contacted`). One record for each interview of the application; `version` corrects one. The worker's own record, so `source` stays `self_attested` and `verified` false: it is recorded as the caseworker's, verified ([snap-determination.md](snap-determination.md#the-interview), #45) |
| `/race-ethnicity` | `ethnicity`, `race`: the applicant's own, with the values of [the application](snap-application.md). `null` takes one back. See [Race and ethnicity](#race-and-ethnicity) |
| `/relationships` | `a`, `b`, `kind`: `spouse`, `parent` (a is the parent of b), `parental_control` (a has it of b) or `none` |
| `/income/{record_id}` | `type`, `amount`, `frequency`, `hours_per_week`, `business_expenses`, `for_person_id` |
| `/expenses/{record_id}` | `type`, `amount`, `frequency`, `for_person_id` |
| `/resources/{record_id}` | `type`, `value`, `owed`, `owners`: `[{person_id, share, can_access}]`, all of them. `record_id` is the resource's own, which is also what `answer_with` gives for `resource_ownership` and `resource_use`. Also `use`, what it is used for, and `licensed` for a vehicle (#183): which uses go with which kind is the parameter `snap.resource_use`, and anything else is `answers_conflict`. A use that no longer fits a changed kind is left out again |

**Added or ended after filing** (#182). An income, a bill or a resource that is not on record, or one
that stopped:

| Request (`POST`) | Body |
|---|---|
| `/income` | `answers` as for `/income/{record_id}`, all of `type`, `amount`, `frequency`, and `person_id`: who gets it |
| `/expenses` | `answers` as for `/expenses/{record_id}`, all of `type`, `amount`, `frequency`, and `paid_by` |
| `/resources` | `answers` as for `/resources/{record_id}`, with `type`, `value` and every owner |
| `/income/{record_id}/end`, `/expenses/{record_id}/end`, `/resources/{record_id}/end` | `version`, `ended_on`: the first day it was no longer so, and `reported_on`. Not an answer: there is no `source` |

With `changed_on`, what is added began on that day, and counts from the month after it
([snap-changes.md](snap-changes.md#deciding-a-later-month)). Without it, it was there from the start
and was left off the application: from the application date, or from the day the person joined.
Every owner of a resource must be there by then.

An end keeps what was on record until then as it was, with its source and proof. A resource ends
with all its owners. It is refused with `ended_before_it_began` on or before its first day (rule it
out instead), with `record_changed` for another `version`, and with `answers_conflict` when it
ends or changes on or after that day already. A record that begins after the application date is
found by its `record_id` all the same. Corrected without `changed_on`, it is corrected from its own
first day.

The values are those of the fact types ([fact-types.md](fact-types.md)) and of the application
([snap-application.md](snap-application.md)). Amounts, hours and shares are decimal strings, and
dates are `YYYY-MM-DD`. Months are given by their first day.

```json
{
  "answers": {"weekly_hours": "25", "unfit": false},
  "source": "self_attested",
  "reported_on": "2026-11-20",
  "verified": false,
  "wait_for_proof": false,
  "version": null,
  "changed_on": null
}
```

| Field | Meaning |
|---|---|
| `source` | Who or what says so. Default `self_attested`, the household |
| `reported_on` | When they said it or, if verified, when the proof was seen. Never in the future |
| `verified` | There is proof of everything in `answers`. Default false. The household's own word is no proof |
| `wait_for_proof` | Record an answer without proof beside proved ones. The record is then not verified as a whole, and decisions wait for the answer only where it makes a difference. Default false. See below |
| `version` | The `version` the form was filled from. Needed to change an answer that is on record |
| `changed_on` | Only if something changed in the household after it applied, or after the person joined: since when. Not for `birth-date`, `ssn`, `disability-benefits`, `disqualifications`, `relationships` and `resources/{record_id}`. For something added, when it began |

It answers `200` with `{"records": [Record, …]}`: only the records that the request touched, as they
are now, including those with `counts: false`. After `rule-out` the list is empty. Read
`GET /records` again after each request.

**What nobody knows stays unknown:**
- A field that is left out says nothing. What is on record for it stays.
- `null` means "not known after all" and clears an answer that was recorded by mistake.
- Neither is ever stored as a "no". If nothing in `answers` is an answer, and there is nothing to
  clear, the request is refused (`nothing_answered`).
- `immigration-history` needs all five answers before it can be stored, because the fact type holds
  no unknowns. If only some are known, record those that help with `immigration-status`:
  `prior_status`, `granted_on` or `military_connection`.

**What is proved stays proved.** A record can hold several answers, with one source and one
verification status. The rules want proof of some of them, such as being unfit for work or the hours
worked, and take others on the household's word, such as a pregnancy. So:

- **A record is verified** when every answer that has to be proved is. A "no" or a zero claims nothing
  and needs no proof, except where it is what the record is about, such as an income or who owns
  something.
- **An answer is proved** only by proof of that value, for that day. Another value needs its own.
- **`proved`** keeps what has been proved while the record waits for the rest, each with its source and
  date. Nothing has to be proved twice.

| On record | Sent | The record is then |
|---|---|---|
| None | Answers with proof | Verified |
| None | Answers without proof | Not verified |
| Verified | More answers, with proof | Verified |
| Verified | An answer that needs no proof, without it | Still verified. `without_proof` lists the answer |
| Verified | A "no" or a zero, without proof | Still verified. `without_proof` lists the answer |
| Verified | An answer that needs proof, without it. The last decision knew the record as it is and asked for this answer | Not verified. `proved` lists what was proved |
| Verified | The same, but no decision has asked for it since the record last changed | Unchanged. The request is refused with `proof_on_record`, and the worker chooses (below) |
| Verified | The same, with `wait_for_proof` | Not verified. `proved` lists what was proved |
| Verified | Another value for the only answer that had to be proved, without proof | Not verified. That answer is no longer proved |
| Verified | Another value of the one thing that the record is about (an income, a bill, a home, a resource), without proof | Not verified. `proved` lists the rest |
| Verified | `null` for one of the proved answers | Still verified |
| Not verified | Some answers, with proof. The others need none or are in `proved` | Verified. `without_proof` lists those that are not proved |
| Not verified | Some answers, with proof. Another one still needs it | Not verified. `proved` lists what was proved, and nobody has to prove it again |
| Not verified, some answers proved | Another answer, without proof | Not verified. `proved` stays as it is |
| Not verified, some answers proved | Another value for a proved answer, without proof | Not verified. That answer is no longer proved |
| Not verified, some answers proved | `null` for the only answer that still needs proof | Verified again, by the proof of the answers that are left |
| Not verified, some answers proved | A "no" or a zero for the only answer that still needs proof | Verified again in the same way. `without_proof` lists the answer |
| Contradicted | Anything without proof | Still contradicted |
| Contradicted | Some answers, with proof | Still contradicted. `proved` lists what was proved since |
| Contradicted | Every answer that is not in `proved`, with proof. The values may be others than before | Verified. The contradiction is settled |
| Being checked by USCIS | Anything but the status | Still being checked. `proved` lists what was proved |
| Being checked by USCIS | The status, with proof | Verified if the other answers are proved too. Otherwise not verified, and `proved` lists the status |
| Being checked by USCIS | Another status, without proof | Not verified, and no longer being checked |
| Any | What is on record already, without proof | Unchanged |
| Verified | Another value with `changed_on`, without proof | Verified until that day. From that day on not verified |
| Not verified | Another value with `changed_on`, with proof | Not verified until that day. From that day on verified, if the other answers need no proof or are in `proved` |

`api/tests/snap_proof_cases.yaml` has the same rows, and the tests go through all of them.

**A report that can't be proved yet, beside something that is proved.** A decision reads the proof of
each answer (#155): what is in `proved` counts as verified, and only the report waits for its proof.
The record as a whole is not verified until the report is proved, though, so the two are still
weighed:

- **If the last decision asked for this answer** (it is in `facts_needed`) and the record has not
  changed since, the proof on it was not enough. Without the report there would never be a decision. So
  it is recorded at once and moves to `facts_to_verify`. If the proof doesn't come within the 30 days,
  the worker can decide with `leave_out_unverified`. The others in the household then get their
  decision without this person. If nobody would get anything that way, the application keeps waiting
  and nobody is denied ([snap-determination.md](snap-determination.md#deciding-without-what-is-not-verified)).
- **Otherwise the proof may be enough,** and waiting could only harm the household. The request is
  refused with `proof_on_record`. The worker has these choices:

| Choice | What the next decision does |
|---|---|
| Keep the proof and decide. This is the default | Goes by what is proved. If that is not enough, it asks for the answer, and the report can then be recorded |
| Send the report with its proof (`verified: true`) | Goes by both |
| Send it again with `wait_for_proof: true` | Goes by what is proved, and waits for the report only where it makes a difference. With `leave_out_unverified` it leaves out the report alone |

- **If proof comes for something else while a report waits,** that may be enough by itself. Take the
  report back (`null`, with the `version`): the record is verified again. A decision goes by that
  proof either way, and with `leave_out_unverified` it leaves out only the report. The report stays in
  the history, and can be sent again.
- **`wait_for_proof` changes nothing else.** It is never needed for a record that isn't verified.
- **`student-status`, `household` and `living-situation` never need it,** because decisions take all
  of their answers on the household's word.

**A correction or a change.** Without `changed_on`, the answer is for the application date. It is
recorded as valid from then or corrects what is on record, so the next decision sees it. With
`changed_on` it was true only from that day, after the application date: what was there until then
stays, and this application's decision does not count it (`counts` is false).

**Two workers at once.** Answers are added to what is on record at that moment, so two workers who
answer different questions keep both. Changing an answer that is on record needs its `version`. If
someone else has changed the record since, or no version was sent, the request is refused
(`record_changed`) and nothing is saved.

#### By kind

- **`disqualifications`.** A match is only a lead: it is recorded as `pending` and bars nobody. Once
  it is confirmed, `verify` the record. An empty list means "checked, and nothing found".
  - To take a match off, send the rest with `verified: true`: ruling it out needs a source too.
  - `verified: true` with a new match is refused, unless the record is verified already. Then it is
    required, because an unverified match would suspend the verified one.
- **`ssn`.** The number is encrypted and never given back, not even in part. `status` says why there
  is none. Whether SSA confirms the number is not recorded here, because nothing waits for it.
- **`home` and `living-situation`.** Nobody is asked to name a treatment center, a shelter or a group
  home. `homeless` covers shelters, and
  staying in someone else's home for up to 90 days (7 CFR 271.2). For someone in a place whose residents may still take part, send
  `place: "exempt_facility"` without saying which kind, and no address. `place` outweighs the home.
- **`work-status`.** `other_exemption` is any other exemption from the work rules. Never say which.
- **`lives-together`, `eats-together`.** A "no" records them as living or eating on their own.
- **`eats-together`.** An answer about one person can change the one about another: whoever joins the
  applicant makes the applicant's answer a yes, and a "no" of the applicant makes everyone's a no.
  Proof of the answer before doesn't prove the new one. So the changed record shows the `source`,
  `reported_on` and `verification` of the record that changed it, or `unverified` if that one is
  contradicted. Its `version` is a new one. Read `GET …/records` again after such an answer.
- **`income`, `expenses`.** Something that turned out not to exist is recorded with the amount
  `"0"`, which keeps the proof.
- **`income`.** `hours_per_week` goes with `hourly`, and only with it. An income that comes less often
  than monthly needs its monthly amount: send `frequency: "monthly"` and that amount.
  `for_person_id` goes with `foster_care`, and only with it: whom the foster care or guardianship
  payment is for, someone other than who gets it. Another type clears it (#164).
- **`resources`.** Verified only here, not with `verify`: the application asks neither what is owed
  nor whether the owner can get at it, so `verified: true` needs `value`, `owed` and `owners`.

### Proof and contradictions

These are about a record as it is. Each needs the `version` that the worker saw, and answers like the
requests above.

| Request (`POST`) | Body | What it records |
|---|---|---|
| `/records/{record_id}/verify` | `version`, `source`, `verified_on` | There is proof of everything on the record |
| `/records/{record_id}/contradict` | `version`, `contradicted_by`, `found_on` | Another source says otherwise (`discrepant`). The answers stay as they are. Decisions wait until it is settled, if it matters |
| `/records/{record_id}/rule-out` | `version`, `source`, `verified_on` | It turned out not to be so at all. Only for `stay`, `disability-finding`, `disability-benefits`, `pregnancy`, `job` and `status-declined`, which is the only action a decline has |
| `/records/{record_id}/uscis-check` | `version`, `sent_on` | USCIS is checking a noncitizen's status (Form G-845). It is `pending`, and nobody is delayed or denied over it |

**Sources** that can prove or contradict something: `caseworker`, `document`, `collateral_contact`,
`fdsh_ssa`, `fdsh_vlp`, `work_number`, `swica`, `ssa_sves`, `ui_agency`, `tanf_agency`. IRS data is refused everywhere: it is
federal tax information, and so is the fact that it disagrees.

**A fact that is ruled out keeps its proof.** `rule-out` closes the record with a last version that
holds the source and the date ([bitemporal-evidence.md](bitemporal-evidence.md)). So does a
relationship or an owner that is taken off. A match that is taken off the disqualifications has them
on the corrected record.

**What the other source says is not asked for,** only which source it is and when that was found.

**To settle a contradiction,** `verify` the record if it was right, send the right answers with
`verified: true`, or rule it out. The answers can be proved one after the other.

**Two contradictions are not recorded this way:**
- A Social Security number that SSA can't confirm. It must not delay the household
  (7 CFR 273.2(f)(1)(v)).
- An immigration status that USCIS is checking. Use `uscis-check` (7 CFR 273.2(f)(10)(iii)). While it
  is `pending`, `contradict` is refused. Record the result with `verify` or `immigration-status`.

### Electronic income checks

`POST /v1/snap/applications/{id}/income-check` (#43), with an empty body. Code:
`app/services/snap_income_check.py`. Tests: `api/tests/test_snap_income_check.py` and
`api/golden/snap/eligibility.yaml`.

The State uses its income and eligibility verification system to verify what a household gets (7 CFR
272.8, 273.2(f)(9)). This asks these sources about everyone who has a Social Security number on record,
members or not, including someone who joined later: wage data (state wage records or The Work
Number), the Social Security Administration, and the agencies that administer unemployment insurance
and TANF (RI Works). It answers `200` with `{"asked", "without_ssn"}`, in counts
only. Read `GET /records` for what changed, and decide again. `409 refused` if a source wouldn't be
asked; nothing is recorded then. The only clients are `SyntheticIncomeData`, `SyntheticBenefitData`
and `SyntheticStateBenefitData`: synthetic numbers only, and never in production. The IRS is never asked.

SNAP has no test of reasonable compatibility, as Medicaid has. What matters is which source it is:

| Source | On record | What is recorded |
|---|---|---|
| **The agency that pays it**: SSA for Social Security and SSI, `ui_agency` for unemployment, `tanf_agency` for TANF. Verified upon receipt (273.2(f)(9)(iii)) | The same amount a month, to the dollar | What isn't proved yet is verified by the agency |
| | One unproved amount, and the agency pays another | Corrected to what it pays, verified. Unemployment is recorded by the week, as it is paid |
| | Nothing, and the agency pays something | Added, verified |
| | Documents prove another amount, the agency pays nothing, or several amounts that don't add up | Contradicted by the agency: what it says is in question, so the household settles it |
| **Wage data**: unverified upon receipt (273.2(f)(9)(iv)) | Nothing, and wages were found | Added **unverified** as a lead. Decisions wait until it is verified independently |
| | Wages or tips that are not proved and come to less than was found | Contradicted by the source |
| | As much as was found, or more | Nothing changes: wage data proves no wages, so pay stubs are still needed |
| | Wages that are proved | Nothing changes: no other proof is needed |

- **A lead** is settled like any record: `verify` it, or answer with the right amount, or `"0"`, and
  what shows it. It is never contradicted by wage data, and is not added twice.
- **A contradiction that a worker settled** isn't opened again when the same source is asked again.
- **Expedited service** goes by what the household reported. Wages that only wage data found are left
  out of it (`lead` in the input of `snap.eligibility`), so old wage data can't slow a household down.
  Benefits can be paid before the lead is verified, like other proof (273.2(i)(4)(i)(B)).
- **What each source said** is kept beside the records, as the registered facts `income_data`,
  `benefit_data` and `state_benefit_data` (272.8(e)), whether or not anything changed.

**Interpretations to confirm (#43):**
- Documents that prove wages are taken as the independent verification, even if wage data found more.
- "The same amount" is to the dollar, as SNAP counts income (273.10(e)(1)(ii)(A)).
- An agency having no record of a payment is a question to settle, and not proof that there is none.

**Not yet:** nothing sends the household the written request with its 10 days to respond (273.2(f)(9)(v)):
the worker does.

### Electronic status checks

`POST /v1/snap/applications/{id}/status-check` (#43), with an empty body. Code:
`app/services/snap_status_check.py`. Tests: `api/tests/test_snap_status_check.py`.

The State verifies the immigration status of every noncitizen who applies through SAVE (7 CFR
273.2(f)(1)(ii), (10)). It answers `200` with `{"asked", "confirmed", "without_ssn"}`, in counts only.
The only client is `SyntheticStatusData`, shared with MAGI: synthetic numbers only, and never in
production (`409 refused`, and nothing is recorded). The real service is asked with a document number.

- **Who is asked about:** noncitizens who gave a status that isn't proved, and have a Social Security
  number on record. Not citizens, whose status is verified only if it is questionable (273.2(f)(2)).
  Not whoever declined to give a status, or doesn't want USCIS asked: they take no part. Not someone
  USCIS is checking already.
- **Confirmed:** the status is proved by `fdsh_vlp`, with the date SAVE gives. Anything else that has
  to be proved, such as quarters of work, still has to be.
- **Not confirmed, or no record:** nothing changes. The State has to send USCIS Form G-845. The worker
  does, and records it with `uscis-check`. From then on nobody is delayed or denied over the status
  (273.2(f)(10)(iii)). The check never says that a form was sent.
- **Every check is kept** as the registered fact `snap_status_check` (273.2(f)(10)(v)). MAGI's
  `status_check` is another fact, because it begins a Medicaid reasonable opportunity period.

## The history of a record

`GET /v1/snap/applications/{id}/history` (#156) gives every version of every record that was ever on
file for the day of application or later, also of those that were ruled out or taken back since and are
no longer in `GET /records`. `?record_id=` gives only that one, so that no more is shown than needed. It
changes nothing. Code: `api/app/services/snap_history.py`.

A household can contest a decision, and may examine its case file and the proof that was used
(7 CFR 273.15(p)(1)). So a hearing has to be able to see what a decision rested on.

| Field | What it says |
|---|---|
| `record_id`, `kind`, `person_id` | As in `GET /records` |
| `series_id` | The same for records that follow each other, because something changed on a date (`changed_on`) |
| `on_record` | Whether it is on record now. `false` if it was ruled out or taken back |
| `versions` | Oldest first |

Each version has its `answers`, `source`, `reported_on`, `verification`, `without_proof`,
`contradicted_by`, `contradicted_on`, `valid_from` and `valid_to`, like a record, and:

| Field | What it says |
|---|---|
| `recorded_at`, `superseded_at` | From when until when this was on record. A decision rested on the version with `recorded_at <= created_at < superseded_at`, or no `superseded_at` |
| `recorded_by` | Who recorded it, from the audit log: an id, never a name. `null` if there is no audit event |
| `proved` | The answers that are proved on a record that isn't verified as a whole, each with its source and date |
| `ruled_out` | `true` for the last version of a record that turned out not to be so. Its `source` and `reported_on` are those of what shows that. It repeats the answers it rules out, and was never believed itself |

- **Who may read it:** those with `determination:read`, so eligibility workers and supervisors.
  Assisters may not: they would see a match in the disqualification records. A role for hearing
  officials comes with #47.
- **Every read is audited** as a disclosure of each version shown.
- **The same is left out as in `GET /records`:** where someone stays, what kind of facility it is, a
  pregnancy's details, and Social Security numbers.
- **`resources`, `lives-together` and `eats-together`** depend on other people's records too. A
  version shows them as they were when it was recorded. What someone else's record changed
  afterwards is in the history of that one.

**Before it is given to a household,** someone has to take out what may not be released: who gave
information about the household without its knowledge, and anything about pending criminal prosecutions
(273.15(p)(1)). A match for a fleeing felon can be about one, and a `collateral_contact` can be such a
person. The response doesn't mark either.

## Race and ethnicity

The applicant can answer after filing, change an answer or take it back (7 CFR 272.6(g)). A worker
records it at `/race-ethnicity`, and only as the applicant's own word: never from how someone looks,
their name or their language.

- **It takes no proof.** `source` stays `self_attested` and `verified` false, or it is
  `answers_conflict`. The record's `verification` is `not_required`, and `answer` is its only action.
- **No decision reads it,** so no open fact names this request, and recording it changes no other
  record. It is a fact of its own so that correcting it leaves the proof of the date of birth alone.
- **`declined`** says that they chose not to say. `null` says that there is no answer.
- **There is no `changed_on`.** What the applicant says now holds from the application date.
- **`version`** is needed to replace or take back an answer, not to add one that is missing.

## Errors

422 and 409 have the shape of a validation error, `{"detail": [{"type", "loc", "msg"}]}`, and never
repeat what was sent. Nothing is saved. `msg` is in English and neutral; translate by `type`.

**`loc`** says where:

| Where | `loc` |
|---|---|
| A field of `answers` | `["body", "answers", "weekly_hours"]` |
| `answers` as a whole | `["body", "answers"]` |
| Any other field of the body | `["body", "reported_on"]` |
| A field of an object | `["body", "answers", "address", "zip5"]` |
| An item of a list | `["body", "answers", "disqualifications", 0]` |
| A field of an item | `["body", "answers", "owners", 0, "share"]` |
| The owners together | `["body", "answers", "owners"]` |
| An id in the address | `["path", "record_id"]`, `["path", "person_id"]` or `["path", "application_id"]` |

| Status | `type` | Meaning |
|---|---|---|
| 404 | | `{"detail": "not found"}`: the application, or a person or record that is not about it. It never says whether the id exists elsewhere. This goes for ids in the body too |
| 422 | `nothing_answered` | Nothing in `answers` is an answer |
| 422 | `answer_needed` | Another answer has to come with it. `loc` says which |
| 422 | `answers_conflict` | Two answers can't both be true, or the record can't hold them together |
| 422 | `proof_needed` | `verified: true` with the household's own word, or a match taken off without proof |
| 422 | `verify_separately` | A new match can't be recorded as verified at once |
| 422 | `date_in_future`, `date_format`, `birth_after_application`, `birth_too_early` | As for the application |
| 422 | `change_not_after_application` | `changed_on` is not after the application date. Leave it out |
| 422 | `first_of_month` | A month that isn't given by its first day |
| 422 | `ssn_invalid` | Not a number SSA could have issued |
| 409 | `record_changed` | Someone changed the record, or no `version` was sent. Read it again |
| 409 | `proof_on_record` | Other answers on the record are proved, and no decision has asked for this one since the record last changed. Decide first, or send it with its proof or with `wait_for_proof` |
| 409 | `being_changed` | Someone is recording or deciding right now. Try again |
| 409 | `not_for_this_record` | The record doesn't allow this action. See `actions` |
| 409 | `ssn_in_use` | The number is on record for someone else, who may be the same person |
| 409 | `person_merged` | The record of someone on the application was merged into another |
| 429 | `too_many_numbers` | This user gave too many Social Security numbers lately ([how many](#how-many-numbers)). `Retry-After` says in how many seconds one may be given again |

Other 422 types are Pydantic's, such as `missing` and `extra_forbidden`.

## Who may do this

| Role | `evidence:record` | Why |
|---|---|---|
| Eligibility worker, supervisor | Yes | They decide the application |
| Assister | **No** | They help a household apply, so they must not be the ones who vouch for its proof, and they may not see a match in the disqualification records. They can't see what a decision still needs either. `person:write` still lets them file an application |
| Everyone else | No | They have no access to other people's data |

So recording has a permission of its own instead of `person:write`. A refusal is audited.

## Audit and logs

- **Every write** is audited by the evidence services, with the record, the people and the data
  classes.
- **Every response** is a disclosure of the records in it, with the column names. It is recorded
  before the commit, so nothing is saved if that fails.
- **Every SSN given** is audited as a search (fields `value:ssn` and `answer`), before it is
  compared, since a refusal would show that the number is on record. When it turns out to be
  someone else's, the event is about the person answered for, never whose number it is.
- **No value gets into the audit log or the application log,** nor which source contradicts something.
  Logs have the application and record ids only.
- **How it is stored:** a contradicted record keeps the household as its source. Which source
  contradicts it, and since when, is in the record's `change_reason` in a fixed form. No free text is
  accepted anywhere.

### How many numbers

A number given as an answer is compared with every record, and `ssn_in_use` says whether it is
on someone's. So one user may give at most `SSN_ANSWER_LIMIT` numbers (20) in any
`SSN_ANSWER_WINDOW_MINUTES` (60). Without this limit, the route could be used to find out which
numbers are on record (QA finding S5, 2026-12-22; NIST AC-7, SI-10; OWASP ASVS 2.2.1).

- **Every number counts**, whether or not it is on record, valid or not. Once a user reaches the
  limit, every number they give is refused alike with 429, on record or not. Refusing only some
  would itself answer the question.
- **What doesn't count:** answers that give no number, such as `status`.
- **Counted from the audit log.** The count uses that user's search events marked `answer` with
  outcome `success`, so it holds across API processes and needs nothing stored. A refused number
  is audited too, with outcome `denied`, and isn't counted. A per-user advisory lock makes two
  numbers given at the same moment count one after the other.
- **A refusal is logged** as `snap.ssn_answer_limited`, with the application id only, so that
  monitoring can alert on it.

## Every fact

`answer` is the request that records or corrects it. `verify` and `contradict` are the requests about
its record. `snap_open_facts.py` holds this table as code, and a test checks that it covers `FACTS`.

| Fact | `answer` | `verify` | `contradict` |
|---|---|---|---|
| `identity` | `identity`, for the applicant | Yes | Yes |
| `interview` | `interview`, a new one each time | No | No |
| `birth_date` | `birth-date` | Yes | Yes |
| `homeless` | `home`, for the applicant | Yes | Yes |
| `living_arrangement` | `home` or `living-situation`. A contradicted home: `home`. A contradicted stay: none, so `answer_with` is empty and `verify` or `rule-out` settles it | Yes | Yes |
| `arrangement`, `pays_reasonable_board`, `joins_household` | `living-situation` | Yes | Yes |
| `lives_together` | `lives-together` | Yes | Yes |
| `eats_together` | `eats-together` | Yes | Yes |
| `relationship` | `relationships` | Yes | Yes |
| `migrant_or_seasonal_farmworker`, `destitute_migrant`, `tanf_funded_service`, `average_expenses` | `household` | Yes | Yes |
| `receives_tanf` | `ri-works-coverage` | Yes | Yes |
| `disqualifications` | `disqualifications` | Yes | Yes |
| `ssn` | `ssn` | `status` only | `status` only |
| `immigration_status` | `immigration-status`, or `status-declined` if the household won't give or document it | Yes | Yes, unless USCIS is checking it |
| `work_quarters` | `immigration-status` | Yes | Yes, unless USCIS is checking it |
| `qualified_since` | `immigration-status` or `immigration-history` | Yes | Yes |
| `earlier_statuses`, `military_connection` | `immigration-history` or `immigration-status` | Yes | Yes |
| `exempt_groups`, `lawfully_residing_on_august_22_1996` | `immigration-history` | Yes | Yes |
| `disability_benefit`, `reported_disabled` | `disability-benefits` | Yes | Yes |
| `disability_finding` | `disability-benefits`, for another benefit | Yes | Yes |
| `receives_ssi` | `income` | Yes | Yes |
| `enrolled_half_time`, `in_elementary_or_high_school`, `in_school_or_training_half_time`, `work_study`, `on_the_job_training`, `training_program_placement`, `adequate_child_care` | `student-status` | Yes | Yes |
| `weekly_work_hours` | `work-status` or `income` | Yes | Yes |
| `unfit`, `pregnant`, `indian`, `waived_area`, `workfare`, `unpaid_work_hours`, `work_program_hours`, `complying_with_tanf_work`, `cares_for_incapacitated`, `unemployment_compensation`, `treatment_program`, `countable_months_used`, `worked_80_hours_in_30_days`, `lost_regaining_work` | `work-status` | Yes | Yes |
| `weekly_earnings`, `income`, `hours_per_week` | `income` | Yes | Yes |
| `monthly_amount` | `income` or `expenses`, as its record | Yes | Yes |
| `business_expenses` | `income`, for self-employment or rental | Yes | Yes |
| `expense`, `medical_expense_is_for`, `utility_kind` | `expenses` | Yes | Yes |
| `heating_or_cooling_billed` | `heating-or-cooling` | Yes | Yes |
| `energy_assistance_received` | `energy-assistance` | Yes | Yes |
| `resource`, `resource_ownership`, `resource_use` | `resources` | With `resources` | Yes |

## Limits and out of scope

- **A decision reads the proof of each answer** (#155) on a record that holds several: what is in
  `proved` counts as verified, and the rest waits for its proof or is left out alone. On the
  immigration status record, the date, earlier status, military connection and quarters of work go
  with the status, unless one of them is proved and the other not. On a record that another source
  contradicts, the answers proved since count, and the rest is settled
  ([snap-determination.md](snap-determination.md)).
- **Some columns can't be empty,** so they hold a value although nobody was asked. Such a value is shown
  as `null`, and never as an answer that nobody gave:

  | Value | Shown as an answer if |
  |---|---|
  | `work-status`: `extension_months: []` | it was sent. The record then names it, whether or not it is verified. Or `lost_regaining_work` is `true`. Then the months have to be answered too |
  | `resources`: `owed: "0"`, and an owner's `can_access: true` | the record is verified, or they are in `proved`. **Sent without proof they can't be told apart,** so they stay `null` until they are confirmed |
  | `immigration-status`: `military_connection: false` | never. It can't be sent there, only in `immigration-history` |

  `extension_months` and `owed` can't be sent as `null`. Leave them out instead.
- **`joins_household: false` on a record from before version 2** of the living situation is shown as
  `null`, because it was also stored when nobody had asked (#160).
- **A record has one source.** A verified record names the proof that was recorded last, also for a
  second match that is added to the disqualifications. The history has the others.
- **No page shows the history of a record yet.** Only the API gives it (#47, #48).
- **An immigration status of `american_indian_born_abroad`** stays open after it is recorded, until
  #105 is answered.
- **A change that hasn't happened yet.** `changed_on` can't be in the future. A change after the
  application date counts when [a later month](snap-changes.md#deciding-a-later-month) is decided.
