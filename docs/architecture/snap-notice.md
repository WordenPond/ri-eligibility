# The notice of a SNAP decision

Issue #114. Code: `api/app/notices/` (loads the wording and writes the notice),
`api/app/services/notices.py`, `api/app/routes/determinations.py`, `api/app/schemas/notice.py`.
The words: `api/notices/snap/v1.yaml`. Tests: `api/tests/test_notices.py`,
`test_snap_notice_api.py` and the sample notices in `api/tests/fixtures/notices/`.

A worker can read the approval or denial notice of a
[determination](snap-determination.md) in English or Spanish. It is written from the determination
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
| `not_decided` | The outcome is `unknown` or `pending_verification` |
| `changes_benefits` | The application was approved before, with other members, amounts or dates. The household needs a notice of the change (7 CFR 273.12(c), 273.13), and there is none yet |
| `not_a_snap_decision` | Another rule made the determination, or it isn't about an application |
| `name_missing` | Someone on the application had no legal name on record |
| `parameters_not_reviewed` | The system isn't in [DEMO MODE](demo-mode.md), and nobody had approved a figure that the decision used, or one that only the notice uses (see [Where its facts come from](#where-its-facts-come-from)) |
| `parameters_missing` | One of those figures was not on record |

For the last three, complete the record and decide the application again. The determination that was
already made keeps having no notice.

`changes_benefits` compares with the **first** approval. No later one with other benefits has a
notice, so the first is the only one the household can know.

### The response

```json
{
  "determination_id": "…", "application_id": "…",
  "kind": "approval", "language": "en", "wording_version": 1, "draft": true, "demo": false,
  "dated": "2026-12-14", "addressee": "…", "title": "Your SNAP application is approved",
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

`draft` means that nobody has reviewed the words, and `demo` that a draft figure was used for the
decision or the notice. A passage is one statement, with a list (`items`) or a table (`lines`) under
it if it has one, and the law it rests on. Section ids are the same in both languages.

## What it says

| Section | Approval | Denial | Content |
|---|---|---|---|
| `decision` | Yes | Yes | The decision, the date of the application and the certification period (273.10(g)(1)) |
| `benefits` | Yes | | The amount for the first month and for the others. What the first payment covers, or why there is none |
| `reasons` | | Yes | Each reason code of the household, with the income or resources and the limit |
| `people` | Yes | If it says anything | Who was counted, who can't take part and why, how their income counts, and who isn't in the SNAP household |
| `proof` | If something was left out | | What was left out until it is verified, and what the household would get with it. An unverified [disqualification](snap-determination.md#a-disqualification-that-is-not-verified) isn't mentioned |
| `calculation` | Yes | | From gross income to the monthly amount, line by line |
| `reporting` | Yes | | What to report and by when. The Interim Report, for simplified reporters |
| `apply_again` | Yes | | The last day to apply again without a break |
| `next` | | Yes | That they can apply again. Over a limit, also which assistance would lift it (273.10(g)(1)(ii)) |
| `hearing` | Yes | Yes | The right to a fair hearing, the last day to ask, how, who can help, and the case file (273.15) |
| `help` | Yes | Yes | Whom to call, with `contacts` |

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

The contacts come from `NOTICE_OFFICE_PHONE`, `NOTICE_LEGAL_AID_NAME` and
`NOTICE_LEGAL_AID_PHONE`. Unless they are set, they are fictional, and production doesn't start
without them.

## The words

`api/notices/snap/v1.yaml` has every statement in English and Spanish side by side, with the law it
rests on in `cite`. Details such as `{limit}` are filled in, so no figure is written in the text. The
API reads the file when it starts, and refuses to start if a language is missing, the two fill in
different details, or a source has no known link.

**Nobody has reviewed the wording.** It is `provenance: llm-draft`, and each notice says so. It needs
a SNAP policy reviewer and a fluent reader of Spanish ([instructions](../review/README.md)):

1. Read the samples in `api/tests/fixtures/notices/`: whole notices to five made-up households, in
   each language. They have every text in the file but three denial reasons.
2. Correct the YAML file. Then run `python -m tests.notice_samples` in the API container, and read
   what changed in the samples. A test fails until they match.
3. Set `provenance: reviewed` and say in `approved_by` who the reviewers were, then write the samples
   again. `approved_by` is public.

Once notices are in use, don't edit a version. Add `v2.yaml` with the date it takes effect.

## Interpretations to confirm

| Question | What the notice says | Sources |
|---|---|---|
| What does a simplified reporter report when income is already over 130% of the poverty line at approval? | The literal rule: a *change* that brings income over it | RICR §1.13.1(A)(2)(a). The State may set a second limit for these households ([FNS Handbook 310](https://snapqcs.fns.usda.gov/Welcome/Doc/FNS310Handbook.pdf) §726.3), but RICR names none (#133) |
| Does an adult under the time limit have to report working less than 20 hours a week? | **Nothing.** The sources disagree (#133) | 273.12(a)(5)(iii)(G)(2) says yes. RICR §1.13.1(A)(2)(a)(3) says nothing else has to be reported |
| From which limit do lottery winnings have to be reported? | $4,750, the resource limit with an elderly or disabled member, for everyone | 273.11(r), RICR §1.13.1(A)(2)(a)(2) |
| Does an approval have to say that a disqualification is still being checked? | **Nothing.** The whole household reads the notice, and the State has to verify it, not they | 273.2(f)(11)(ii) wants the person to have the chance to contest a match. That takes a notice of its own, which doesn't exist yet |
| From when do the 90 days to ask for a hearing count? | From the day of the decision, which is the date of the notice | 273.15(g), RICR §1.23(D)(1) |

## Not covered yet

- **Other notices:** that an application is still pending or needs proof (273.2(h)(2),
  273.10(g)(1)(iii)), a match in the disqualification records (273.2(f)(11)(ii)), changes and
  adverse action (273.12(c), 273.13; #131), expedited service before verification, the end of a
  certification period (273.14(b)), and the consolidated work notice (273.7(c)(1)).
- **Sending and keeping them** (#44, #130): mailing, the household's address, its language, and
  whether it was ever given a notice. The texts mention an Interim Report form and a reminder to
  apply again. Nothing here sends those.
- **A bill that makes no difference:** when a household is decided at once without it, the notice
  doesn't say so (#144).
- **The USDA nondiscrimination statement** (RICR §1.1.3), and languages other than English and
  Spanish.
- **The name of a person to contact,** which 273.10(g)(1) asks for if possible.
- **Two people with the same full name** on an application can't be told apart in the text.
