# SNAP decision pages

Issue #116. The browser side of the SNAP determination (#113) and its notice (#114): eligibility
workers and supervisors decide an application, see the result and how it came about, and read the
notice to the household. In English and Spanish.

Code: `frontend/src/pages/` (the four pages), `frontend/src/determination/` (the result and the
explanation) and `frontend/src/lib/determinations.ts` (typed client).

## Pages

| Page | Permission | What it does |
|---|---|---|
| `/snap/applications` | `person:read` | Opens an application by its number, or finds it in a paged, filterable list (date filed, decided or not): [snap-application.md](snap-application.md#listing-applications). Assisters can submit applications but not decide them, so they too need a way back to one they filed |
| `/snap/applications/:applicationId` | `determination:create` | Shows who applied and when, the decisions already made on it (newest first, linked to each), and decides. The worker can leave out what isn't verified; the page says when that is allowed (7 CFR 273.2(f)(3)(ii)). After an approval, they can also pick a [later month](snap-changes.md#deciding-a-later-month) |
| `/determinations/:determinationId` | `determination:read` | The result and the explanation. Under "Next", when the notice was given to the household, or that it was not |
| `/determinations/:determinationId/notice` | `determination:read` | The notice in either language, always with its disclaimers. A worker with `notice:record` can **Record as given** (by hand or by mail, #130), and the givings are listed. Until then, the page says that a reduction or an end [waits for it](snap-changes.md) |

**Until a person has reviewed the SNAP figures, only [DEMO MODE](demo-mode.md) decides anything.**
Every page then has a banner that says so. Each decision made with a draft figure is marked, and so are
those figures in its explanation. Outside DEMO MODE the API answers 409, and the page says why.

Deciding again is always safe, because each decision is recorded separately. So after a lost
connection the page says that it can't confirm the decision, and that the worker can decide again.

## The result

Nobody is eligible until the outcome is `pass`. The other outcomes say what is missing: answers
(`unknown`) or proof (`pending_verification`). Any amounts they come with are headed "not final",
and the page says what they count:

| Outcome | Amounts given | What the page says |
|---|---|---|
| `pending_verification` | `monthly_allotment`, perhaps `…_without_unverified` | They count what was reported, and turn nobody down over an answer when another source has different information |
| `pending_verification`, after leaving facts out | `monthly_allotment`, `…_if_verified` | They leave out the unverified bills, disabilities and people, and count the rest |
| `pending_verification` | None | Even if everything is verified as reported, the household gets nothing |
| `unknown`, after leaving facts out | `…_if_verified` | The same as in the first row |
| `unknown` | `…_without_unverified` | What the household would get without what isn't verified |

A disqualification that isn't verified counts in none of these amounts, and the page says so. If the
household gets nothing as it stands, the page says that this could still change, since verifying or
ruling out a disqualification can help
([snap-determination.md](snap-determination.md#a-disqualification-that-is-not-verified)).

**Benefits before everything is verified** ([snap-determination.md](snap-determination.md#expedited-service-before-everything-is-verified)).
The page says that the decision goes by what was reported, how long it lasts, what is still open and
by when. If only proof of who the applicant is keeps the household from getting them, the page says
that too.

**If the household can choose** whether to include a foster child or a boarder, the page lists what each
choice would bring, so that the worker can tell it. No choice is recommended, and a "no benefit" is
called that only for what is on record now
([snap-determination.md](snap-determination.md#including-a-foster-child-or-a-boarder)).

A pass is not a full certification decision. The page lists what the rules don't check, such as
State residency and the interview ([snap-determination.md](snap-determination.md)).

For those who may record answers, each open fact is a link to
[the place where it is recorded](snap-answer-pages.md). One that nothing can record yet says so.

## The explanation

The trace of a determination is complete, so it repeats itself. `explain.ts` turns it into what the
page shows:

- **Each value is shown once**, at the lowest step that used it.
- A rule and the one step that holds its result are shown as one.
- **"Met" is only said of something that was tested.** A step that works out a value passes whatever
  the value is, so it is called "Worked out" and shows the value. Otherwise the page would say "Met:
  Has a disability" about everyone who has none.
- **For a yes or no, the status is the answer**: "Met" is yes, "Not met" is no. The answer is added
  where that isn't enough. A "yes" that isn't verified can be "Not met", for example.
- A comparison shows how the two numbers really compare: "Not met: … ($9,000 > $3,575)".
- A value from the evidence says whether it is verified, and whether the rule needs it to be.
- When the result isn't a pass, the steps that led to it are open and have a thick line beside them.

It is built from nested lists and `<details>`, not an ARIA tree, so it works with the ordinary keys
of every screen reader. Status is never shown by color alone.

## Words

The rules name their steps, facts and figures in English. Our words for them, in both languages, are
under `explain` in the locale files:

| Group | Words for |
|---|---|
| `steps`, `notes` | Labels and remarks of steps. The key is the label in lower case, with `_` for everything but letters and digits |
| `names`, `facts` | Values in the trace, and facts that are still needed or not verified |
| `choices` | Values that are one of a list |
| `figures`, `reasons` | Policy figures and reason codes |

**A new step, fact, figure or reason code in the SNAP rules needs its words in both files.** Without
them the page falls back on the API's English. A test enforces this (#135): the API harvests every
token the rules can show from the `snap.eligibility` golden cases into
`frontend/src/determination/snapRuleTokens.json` (regenerate with `make snap-words`; a backend test
keeps it current with the rules), and `snapWords.test.ts` fails when any token has no words in
English or Spanish. The few value names the page relabels or hides at render time are listed as
exceptions there.

The pages of the Medicaid programs (MSP, EAD, LTSS and MAGI) show their explanation the
same way and are checked the same way (#254): `app.rules.programs.ssi_vocabulary` harvests the
golden cases of `msp.application`, `abd.ead_application`, `ltss.application` and `magi.application` into
`ssiRuleTokens.json`, also written by `make snap-words`, and `ssiWords.test.ts` checks it. Two things
are particular to those rules:

- Values they number, one of a list, such as `income_2_wages` or `income_2_monthly`, take their words
  from `explain.names.income_n_monthly` when there are words for what follows the number, and else
  from `explain.names.income_n`, with `{{n}}` and the kind in the words of the form as `{{kind}}`.
- The notes in which the SSI method explains what it counted (`income_explained`,
  `resources_explained`) are lines of English with people and amounts in them. The page shows them
  as they are, marked `lang="en"`; their names have words.

## People's data

- Pages read through `usePrivateQuery`. The API records every read as a disclosure, so a page reads
  once, not again when the user returns to the tab. Nothing is kept after the page is closed or the
  user signs out.
- After deciding, the result page reads the determination again, which is a second disclosure.
  Passing it along instead would write personal data to the browser's history.
- Deciding is not a TanStack mutation, because its cache would keep a copy of the result.
- Addresses contain only the ids of applications and determinations.
- Links to the law open in a new tab, because leaving the page signs the user out.

## Not covered yet

- **Printing and sending the notice** (#44). A giving is recorded by hand on the notice page
  ([snap-notice.md](snap-notice.md)); nothing is mailed.
- **A review of the wording.** An AI drafted it in both languages. It needs a policy reviewer and a
  fluent Spanish reader ([instructions](../review/README.md)). `make words` puts the two side by side.
