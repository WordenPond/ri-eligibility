# SNAP intake form

Issues #115 and #125. The browser side of the SNAP application API (#112): staff and assisters with
`person:write` enter a household at `/snap/apply`, review it and submit it.

Code: `frontend/src/intake/` (draft, checks, steps, and `questions.ts` for steps 7 and 8), `frontend/src/lib/snapApplications.ts`
(typed client) and `frontend/src/pages/SnapApplicationPage.tsx` (who may see the form).

The same steps, with one more, are the form for [several programs at once](one-application.md#the-form).

## Steps

1. **People**: application date, each person, and who the applicant is. A status the household
   doesn't want to give is the choice “Does not want to say”, sent as `declined` (#126). The hint
   says plainly that nobody has to, and that everyone else can still apply.
2. **Relationships**: spouses, parent and child, parental control. The form asks "Who is the
   parent?" and "Who is the child?", then repeats the answer as a sentence. It warns when the
   parent is not older than the child (a step-parent may not be, so it is only a warning).
3. **Living and eating together**: everyone, or separate homes and food groups. Adding or removing
   a person asks these again.
4. **Income**, 5. **Expenses**, 6. **Resources**: one entry per source, or none. Choosing "By the
   hour" asks for the paid hours a week, and the amount becomes the pay for one hour. The form says
   how to enter hours that change from week to week: the average of the last four weeks, or what
   the person expects from now on ([the sources](snap-application.md)). A foster care or
   guardianship payment asks whom it is for, someone other than who gets it.
7. **Home and help received**: where the applicant lives, heat, energy assistance, RI Works, a
   TANF-funded service and farm work.
8. **About each person**: a Social Security number, school and work.
9. **Review and submit**. Afterwards the form shows the number of the application and, to those who
   can decide it, a link to the [decision](snap-result-view.md).

## Who is asked what

Steps 7 and 8 ask for [the answers that version 2 added](snap-application.md#version-2-more-questions).
A question is asked only when its answer can make a difference:

| Question | Asked |
|---|---|
| Social Security number | Everyone (7 CFR 273.6) |
| Whether an RI Works grant covers them | When someone receives one, or the household says so |
| School | Anyone the time limit or the student rule can apply to, and a child with earnings (RICR §1.5.3(A)(14)) |
| Work-study, training, child care | A student in higher education at least half time, at the ages of the student rule (273.5). Child care only with a child whose care can matter |
| Hours of paid work | When pay that isn't by the hour doesn't show them |
| Pregnancy, health, unpaid work and the other reasons | Anyone the time limit can apply to (273.24): not with a child under 14 in the household |
| Heat or air conditioning | With an electric bill and no heating bill (273.9(d)(6)(iii)) |
| Race and ethnicity | The applicant alone, always, and it can be left empty (7 CFR 272.6(g)). The form says that it is voluntary, that it changes neither eligibility nor benefits, and why it is asked, and that it is never answered from how someone looks. The words suit a worker and an applicant filling it in alike |
| Energy assistance | When someone is elderly or disabled (RICR §1.5.7(C)(2)(c)(1)) |

- **The ages come from the policy figures** in force on the application date (`GET
  /v2/snap/intake-ages`), never from the form. If they can't be used, because nobody has reviewed them
  or the request failed, everyone is asked everything.
- **"I don't know" is always an answer**, except for the level of school, without which the rest
  can't be recorded. It is sent as no answer, so the question stays open and never counts as a
  "no". Hours can be left empty for the same reason.
- **An answer is only sent while its question is asked.** It stays in the draft if an earlier answer
  hides the question.
- **This only chooses what to ask.** The rules decide from the evidence, and a worker is asked for
  whatever is still missing.

## Entered data stays in memory

- The draft is React state in `IntakeProvider`. It is never written to web storage, the URL, the
  TanStack Query cache or the console. Autocomplete and spellcheck are off, because a browser may
  store or send what is typed.
- The provider sits above the routes, so the browser's Back button doesn't lose the draft. It is
  keyed by user, so signing out and the 15-minute idle lock erase it. Reloading erases it too, and
  the browser warns first.
- **Save to finish later** (#42) is the one way it leaves the browser before it is filed: to the
  API, encrypted, until it is filed or thrown away, and anyone who enters applications may finish
  it ([application-drafts.md](application-drafts.md)). The warning on leaving is then only about
  what changed since.
- `useMe` is keyed by user, not by access token. The token is renewed every few minutes, and a new
  key would unmount the form and lose the draft.

## Errors

- The form checks for missing or malformed answers. Eligibility rules stay in the API.
- A 422 is tied to its field through the error's `loc`; `ApiError` keeps `loc` and `msg` and drops
  the submitted value that FastAPI echoes.
- The form makes a random `submission_key` once per draft and resends it on every attempt. After a
  lost connection or a 5xx it offers a plain retry: the same key with the same answers returns the
  application already recorded, so a retry cannot record it twice (#127). The same key reused for
  different answers is a 409, and the form says the application was already recorded.

## What the contract cannot record

The form doesn't invent fields for these; where it matters, it tells the user.

- **A Social Security number.** A worker records it after filing.
- **What kind of place someone stays in**, or that they are a boarder, roomer or foster child. A worker
  asks after filing, without naming the kind of place.
- **Shared ownership** of a resource, and what is owed on it.

What a resource is used for, and whether a vehicle is licensed, are asked on each resource row whose
kind they matter for (#183). Both may stay open; the uses offered are those of the row's kind
(`RESOURCE_USES` in `snapApplications.ts`), and one that no longer fits a changed kind is not sent.
- **Who an expense is for** (dependent care, medical costs), and self-employment costs.

## Choices

The lists in `snapApplications.ts` are copies of the API's enums. When an enum changes, change the
list and both locale files; a test checks that every choice has a label.
