# The notice of a SNAP decision

Issue #114. Code: `api/app/notices/` (loads the wording and writes the notice),
`api/app/services/notices.py`, `api/app/routes/determinations.py`, `api/app/schemas/notice.py`.
The words: `api/notices/snap/v1.yaml`. Tests: `api/tests/test_notices.py`,
`test_snap_notice_api.py` and the sample notices in `api/tests/fixtures/notices/`.

A worker can read the notice of a [determination](snap-determination.md) in English or Spanish: an
approval, a denial, or what a later decision [changes](snap-changes.md) (#131). It is written from the determination
each time someone asks, and it always comes out the same. Nothing is stored or sent.

**It is not an official notice.** Each one says so at the top: an independent project made it with
made-up data, and it gives or takes away no benefits. The notice of a decision made in
[DEMO MODE](demo-mode.md) starts by saying that. The API returns these as `disclaimers`. Any screen
or print of a notice has to show them.

## Endpoint

`GET /v1/determinations/{determination_id}/notice?language=en` (or `es`) takes the permission
`determination:read`, which only eligibility workers and supervisors have. An unknown id is a 404,
and any other language a 422. Each request records two disclosures in the
[audit log](audit-log.md): the determination, and the names of everyone on the application.

It answers **409 when there is no notice to give**, as
`{"detail": [{"type", "loc", "msg"}]}`:

| `type` | Meaning |
|---|---|
| `not_decided` | The outcome is `unknown` or `pending_verification`, and the application was approved or denied before: a later month or a change that waits. An application that was never decided has a [notice of what is missing](#an-application-that-is-not-decided-yet) |
| `same_as_before` | An earlier decision already made the same change. Its notice is the one to give |
| `period_over` | The certification period ends before the decision could change anything |
| `not_a_snap_decision` | Another rule made the determination, or it isn't about an application. MSP, EAD and LTSS decisions have [their own notice](medicaid-notice.md) |
| `name_missing` | Someone on the application had no legal name on record |
| `parameters_not_reviewed` | The system isn't in [DEMO MODE](demo-mode.md), and nobody had approved a figure that the decision used, or one that only the notice uses (see [Where its facts come from](#where-its-facts-come-from)) |
| `parameters_missing` | One of those figures was not on record |

For the last three, complete the record and decide the application again. The determination that was
already made keeps having no notice.

[snap-changes.md](snap-changes.md) says what a later decision is compared with, and from when it
counts.

### The response

```json
{
  "determination_id": "…", "application_id": "…",
  "kind": "approval", "language": "en", "wording_version": 1, "draft": true, "demo": false,
  "dated": "2026-12-14", "effective_on": null, "addressee": "…", "title": "Your SNAP application is approved",
  "disclaimers": ["An independent open-source project made this notice with made-up data. …", "…"],
  "sections": [{
    "id": "benefits", "heading": "How much you get",
    "passages": [{
      "text": "Your household's SNAP benefits:",
      "items": [],
      "lines": [{"label": "Each month from December 2026 to November 2027", "value": "$668"}],
      "reason_code": null,
      "sources": [{"source": "7 CFR 273.10(e)(2), (g)(1)(i)(A)", "url": "https://…"}]
    }]
  }],
  "contacts": [{"label": "SNAP office", "name": null, "phone": "401-555-0100"}]
}
```

`kind` is `approval`, `denial`, `reduction`, `termination`, `change` or `pending`. For the last three,
`effective_on` is the day from which benefits change. `draft` means that nobody has reviewed the words, and `demo` that a draft figure was used for the
decision or the notice. A passage is one statement, with a list (`items`) or a table (`lines`) under
it if it has one, and the law it rests on. Section ids are the same in both languages.

## What it says

| Section | Approval | Denial | Content |
|---|---|---|---|
| `decision` | Yes | Yes | The decision, the date of the application and the certification period (273.10(g)(1)) |
| `benefits` | Yes | | The amount for the first month and for the others. What the first payment covers, or why there is none |
| `reasons` | | Yes | Each reason code of the household, with the income or resources and the limit |
| `people` | Yes | If it says anything | Who was counted, who can't take part and why, how their income counts, and who isn't in the SNAP household |
| `proof` | If something was left out | If something was left out | What was left out until it is verified, and what the household would get with it. An unverified [disqualification](snap-determination.md#a-disqualification-that-is-not-verified) isn't mentioned. Or what was [not counted because it makes no difference](snap-determination.md#what-makes-no-difference) (#144). [Before everything is verified](snap-determination.md#expedited-service-before-everything-is-verified): what is still owed and by when, that we help to get it, and that a change after that comes without advance notice (273.2(i)(4)(iii)) |
| `calculation` | Yes | | From gross income to the monthly amount, line by line |
| `reporting` | Yes | | What to report and by when. The Interim Report, for simplified reporters |
| `apply_again` | Yes | | The last day to apply again without a break. After a short expedited period: that nothing more is paid until everything is verified |
| `next` | | Yes | That they can apply again. Over a limit, also which assistance would lift it (273.10(g)(1)(ii)) |
| `hearing` | Yes | Yes | The right to a fair hearing, the last day to ask, how, who can help, and the case file (273.15) |
| `help` | Yes | Yes | Whom to call, with `contacts` |

**When benefits change,** the notice has the sections of an approval, or of a denial if they end, with
these differences (273.13(a)(2), RICR §1.14(B)):

| Section | What is different |
|---|---|
| `decision` | That benefits are reduced, end or change, and from when |
| `benefits` | The monthly amount before and after |
| `reasons` | Always there. Which parts of the calculation differ, each with its earlier value, and a longer certification period. When benefits end, the reason codes |
| `hearing` | When benefits are reduced or end: until when to ask so that they stay the same, that they may have to be paid back, and that a good reason for asking late counts |

**A reason about a person** stands in `people`, whatever the outcome, because it is also why the
household is smaller. Every one of the 17 SNAP reason codes has a text, and a test fails if a rule
gets a new one without it. Sensitive reasons are told as they are on record ("our records say that
…"), with a request to say if the record is wrong.

## Where its facts come from

| What | From |
|---|---|
| The decision, amounts and dates | What the determination concluded |
| How an amount was worked out, and the limits | The steps and policy figures in its trace. Only the assessment the decision rests on is read. The trace can also have one of what was reported but isn't verified |
| Deadlines and other figures for what comes after the decision | The parameters as they were held when it was decided, in force on that day: `snap.hearing.days`, `snap.reporting.days`, `snap.reporting.unearned_income_change`, `snap.certification.deadlines` and `snap.resource_limit` |
| Names | The legal names on the day of the decision, as known when its evidence was read |
| The words | The wording in force on the day of the decision |
| The date of the notice | The day of the decision in Rhode Island |
| **Whom to call** | The settings, as they are **today**. This is the only part that can change |

So a later correction of a name, a fact, a figure or a text changes the next determination's notice,
and never this one's.

The contacts come from `NOTICE_OFFICE_PHONE`, `NOTICE_OFFICE_ADDRESS` (said only in the notice of
expiration, [snap-recertification.md](snap-recertification.md)), `NOTICE_LEGAL_AID_NAME` and
`NOTICE_LEGAL_AID_PHONE`; the notices about a hearing ([appeals.md](appeals.md#notices)) add
`NOTICE_HEARING_OFFICE_NAME`, `NOTICE_HEARING_OFFICE_PHONE` and `NOTICE_HEARING_OFFICE_ADDRESS`. Unless they are set, they are fictional, and production doesn't start
without them.

## The words

`api/notices/snap/v1.yaml` has every statement in English and Spanish side by side, with the law it
rests on in `cite`. Details such as `{limit}` are filled in, so no figure is written in the text. The
API reads the file when it starts, and refuses to start if a language is missing, the two fill in
different details, or a source has no known link.

**Nobody has reviewed the wording.** It is `provenance: llm-draft`, and each notice says so. It needs
a SNAP policy reviewer and a fluent reader of Spanish ([instructions](../review/README.md)):

1. Read the samples in `api/tests/fixtures/notices/`: whole notices to fourteen made-up households, in
   each language. They have every text in the file but three denial reasons.
2. Correct the YAML file. Then run `python -m tests.notice_samples` in the API container, and read
   what changed in the samples. A test fails until they match.
3. Set `provenance: reviewed` and say in `approved_by` who the reviewers were, then write the samples
   again. `approved_by` is public.

Once notices are in use, don't edit a version. Add `v2.yaml` with the date it takes effect.

## Interpretations to confirm

| Question | What the notice says | Sources |
|---|---|---|
| What does a simplified reporter report when income is already over 130% of the poverty line at approval? | The literal rule: a *change* that brings income over it, which asks nothing more of a household already over it (the reading that favors it) | RICR §1.13.1(A)(2)(a). The State may set a second limit for these households ([FNS Handbook 310](https://snapqcs.fns.usda.gov/Welcome/Doc/FNS310Handbook.pdf) §726.3), but RICR names none (#133) |
| Does an adult under the time limit have to report working less than 20 hours a week? | **Yes, by name:** each member who takes part and is not excepted from the time limit (an exception that is not known counts as none), within the same time as income over the limit, or among the changes to report (#133) | Settled by federal law: 273.12(a)(5)(iii)(G)(2) and (a)(1)(vii) require it whatever the reporting system, and 273.24(b)(8) requires telling every such adult in writing. RICR §1.13.1(A)(2)(a)(3) does not repeat it, but cannot take away a federal duty |
| From which limit do lottery winnings have to be reported? | $4,750, the resource limit with an elderly or disabled member, for everyone | 273.11(r), RICR §1.13.1(A)(2)(a)(2) |
| Does an approval have to say that a disqualification is still being checked? | **Nothing.** The whole household reads the notice, and the State has to verify it, not they | 273.2(f)(11)(ii) wants the person to have the chance to contest a match. That takes a notice of its own, which doesn't exist yet |
| From when do the 90 days to ask for a hearing count? | From the day of the decision, which is the date of the notice | 273.15(g), RICR §1.23(D)(1) |

## Recording that it was given (#130)

A notice is written on demand and nothing is sent, so on its own the record does not show whether a
household was ever told. That matters: the 90 days to ask for a fair hearing run from the date of
the notice (273.15(g), RICR §1.23(D)(1)), and a household that says it was never told can only be
answered from a record. `notice_delivery` keeps one, added to and never changed:

| Field | Holds |
|---|---|
| `determination_id` | The decision whose notice was given |
| `language`, `wording_version`, `kind` | What was given, so it stays reproducible even after the words change |
| `method` | How: `in_person` (by hand) or `by_mail`. Sending (#44) will add more ways |
| `given_on` | The day the household was given it, or it was mailed (today in Rhode Island by default) |
| `effective_on` | From when benefits change, if the notice is about that |
| `created_by`, `created_at` | Who recorded it (an actor id, never a name), and when |

`person_id` and `other_person_ids` are copied from the determination so the audit log names the
whole household. The table is insert-only (`rie_immutable_guard`) and deny-by-default under RLS.

- `POST /v1/determinations/{id}/notice/given` takes `notice:record` (eligibility workers and
  supervisors). The notice is rendered first, so there must be one to give: the body is
  `{language, method, given_on?}`, the answers are **409** for the same reasons as reading it and
  **422** when `given_on` is in the future or before the decision. The create is audited, naming
  everyone on the application.
- **Recording the notice of a reduction or an end makes it take effect,** on its `effective_on`. So it
  is also refused when it comes too late (422), when the application was decided again (409
  `decided_again`) or is being decided at that moment (409 `already_being_decided`). See
  [snap-changes.md](snap-changes.md).
- `GET /v1/determinations/{id}/notice/given` takes `determination:read` and lists the givings,
  earliest first. The [result page](snap-result-view.md) shows them; the notice page offers
  **Record as given** and lists them.

What was given stays reproducible because the notice is rendered from the determination, which pins
the day of the decision and so the wording version in force then. A later correction changes the
next determination's notice, never this record of what already went out.

## An application that is not decided yet

An `unknown` or `pending_verification` determination on an application that was never approved or
denied has a notice of `kind` `pending` (#159). It is the written request for what is missing, and
the notice of pending status at day 30 (RICR §1.3.8(A)(1), (B)(1)(c); 273.2(c)(5), (h)):

| Section | Content |
|---|---|
| `decision` | That the application is not decided yet, and when they applied |
| `missing` | The answers nobody has given (`facts_needed`) and what has to be proved (`facts_to_verify`), by person, with examples of proof. The day to give them by, `respond_within` days after the notice is dated. That we help to get them. That the application can be denied if they are still missing on the day `deny_after` days after the application, or on the day they are due if that is later, and that it goes on if they come by then. A disqualification that the State has to verify is not listed. If nothing is for the household to do: that it doesn't have to do anything, and that a delay on our side doesn't cost it the benefits from the day it applied |
| `hearing` | That it can ask for a fair hearing if it thinks we take too long, or disagrees with what we ask for |
| `help` | Whom to call |

The days are in `snap.application.days`: 30 to decide, at least 15 to answer, and 60 before a
denial. RICR §1.3.8(C)(1)(a) also allows a denial 15 days after a request without an answer, and
(A)(1)(b) gives the household until day 60. The notice uses day 60, which helps the household,
until a reviewer decides (#159).

**Recording that it was given** is the record that the household was asked, in writing, with an
offer of help and enough time. So it is refused unless:
- it is given on the day it is dated. Its days count from that day. Decide again for a notice dated
  today (422);
- it is about the latest determination of the application, whatever its outcome (409
  `decided_again`).

Whom the application waits on, and from when it could be denied, is in
[snap-clock.md](snap-clock.md). Nothing denies it yet (#159).

An approval after a delay the household caused says why the month of application is not paid
(`benefits.not_paid`). See [snap-clock.md](snap-clock.md#the-month-of-application-after-the-households-delay).

A household denied for what it did not give gets a denial notice. Its reason lists what was asked
for, when and by when. See [snap-clock.md](snap-clock.md#denying-for-what-the-household-did-not-give).

## Other notices

- A check for benefits lost in a past month: [snap-restoration.md](snap-restoration.md).
- The notice of match results from the National Accuracy Clearinghouse: [nac.md](nac.md) (#37).

## Not covered yet

- **Other notices:** a match in the disqualification records (273.2(f)(11)(ii)) and the
  consolidated work notice (273.7(c)(1)). The end of a certification period (273.14(b)) has its
  notice of expiration: [snap-recertification.md](snap-recertification.md).
- **Sending them** (#44): mailing to the household's address in its language. The texts mention an
  Interim Report form and a reminder to apply again. Nothing here sends those; a giving is recorded
  by hand (#130).
- **The USDA nondiscrimination statement** (RICR §1.1.3), and languages other than English and
  Spanish.
- **The name of a person to contact,** which 273.10(g)(1) asks for if possible.
- **Two people with the same full name** on an application can't be told apart in the text.
