# Applying for Medicaid for elders and adults with disabilities, and deciding it

Issue #231. Code: `api/app/schemas/ead_application.py`, `api/app/services/ead_applications.py`,
`api/app/routes/ead_applications.py` and the rule `abd.ead_application`
(`api/app/rules/programs/abd/ead_application.py`). Tests: `api/tests/test_ead_applications.py`,
`api/tests/test_abd_ead.py` and `api/golden/abd/ead_application.yaml`. The rules are described in
[abd.md](abd.md).

The application works as the Medicare Savings Program one does
([msp-application.md](msp-application.md)), and shares its code: `SsiApplicationIn` for the
contract, `SsiApplicationService` (`api/app/services/ssi_applications.py`) for recording and
reading, and `api/app/rules/programs/abd/reported.py` for making income a month's income. Only
what differs is here.

**A pass grants eligibility, not yet enrollment.** A decision that passes grants an `ead`
segment until its renewal, as for MSP ([msp-application.md](msp-application.md#eligibility)).
Its notice is in [medicaid-notice.md](medicaid-notice.md), and citizenship and
immigration status decide as in
[msp-application.md](msp-application.md#citizenship-and-immigration-status).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/ead/applications` | `person:write` | as for MSP |
| `POST /v1/ead/applications/{id}/determine` | `determination:create` | as for MSP: one determination of `abd.ead_application` for each person applying, the applicant first |
| `GET /v1/ead/applications` | `person:read` | as for MSP (#48) |
| `GET /v1/ead/applications/{id}` | `person:read` | as for MSP |
| `GET /v1/ead/applications/{id}/determinations` | `determination:read` | as for MSP |
| `POST /v1/ead/applications/{id}/income-proof` | `evidence:record` | as for MSP ([proof](msp-application.md#proof-of-income-and-resources), #43) |
| `POST /v1/ead/applications/{id}/resource-proof` | `evidence:record` | as for MSP |
| `POST /v1/ead/applications/{id}/asset-check` | `evidence:record` | as for MSP ([asset checks](msp-application.md#electronic-asset-checks), #43) |
| `POST /v1/ead/applications/{id}/income-check` | `evidence:record` | as for MSP ([income checks](msp-application.md#electronic-income-checks), #43) |

`determine` takes an optional `{"month": "2026-12-01"}`. Without it, the month of application.
A month before it is one of the retroactive months, decided without deeming, or, further back,
`EAD-NOT-THIS-MONTH`. Each endpoint decides, lists and reads only its own applications; another id is `404`.
EAD and LTSS applications share a program, so each knows its own by its applicant's answers
(`ead_answers` or `ltss_answers`).

## What the application holds

As the MSP application, without Medicare and the Extra Help answers, and with, for each person:
- `applying`, kept in the registered fact `ead_answers` ([fact-types.md](fact-types.md));
- `disabled`: what the person says, recorded as a self-reported disability;
- `findings`: up to one of each `type` (`disabled`, `blind`), each with `found_by`, the source
  of the finding (`ssa`, `state_review_team`, `railroad_retirement_board`, `veterans_affairs`,
  `physician_statement`). They are recorded as disability evidence the applicant reports, so not
  verified. `self_reported` is refused here (`answers_conflict`): that is `disabled`.

## What is read

- **Age** on the last day of the month decided (65 "in or before the month",
  210-RICR-40-05-1 §1.9.2(A)(1)).
- **Blind and disabled:** a finding of SSA or the State's review team counts before any other.
  As recorded from the application, it isn't verified, so the decision is pending until it is
  proved. Any other finding waits for the review team: the outcome is unknown.
- **SSI:** SSI income reported for the person decided.
- **Spouses, income and resources:** as for MSP. A spouse at home who isn't applying is deemed
  in the month of application and later, never in a retroactive month.

The values shown are `countable_income`, `ead_income_limit` and, for a month before the
application, `months_before_application`.

## The worker's screens

Issue #48. The pages of the Medicare Savings Programs
([msp-application.md](msp-application.md#the-workers-screens)) with the program `ead`:
`/ead/apply` to enter an application, `/ead/applications` to find one, and
`/ead/applications/{id}` to decide a month. Their words are under `ead` in
`frontend/src/i18n/locales/{en,es}.json`. What differs:

- The form asks nothing about Medicare or Extra Help. For each person it asks who, if anyone,
  found them disabled and who found them blind, from the sources above; "No finding" sends none.
  What the person says themselves stays the yes-or-no question `disabled`.
- A decision is told apart from an LTSS one, which shares its program, by its rule
  (`abd.ead_application`). Its view shows the countable income and the limit for the month and,
  for a month before the application, how many months before.
- What a decision grants is named `ead`, "Medicaid for elders and adults with disabilities".
