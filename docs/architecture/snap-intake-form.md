# SNAP intake form

Issue #115. The browser side of the SNAP application API (#112): staff and assisters with
`person:write` enter a household at `/snap/apply`, review it and submit it.

Code: `frontend/src/intake/` (draft, checks, steps), `frontend/src/lib/snapApplications.ts`
(typed client) and `frontend/src/pages/SnapApplicationPage.tsx` (who may see the form).

## Steps

1. **People**: application date, each person, and who the applicant is.
2. **Relationships**: spouses, parent and child, parental control. The form asks "Who is the
   parent?" and "Who is the child?", then repeats the answer as a sentence. It warns when the
   parent is not older than the child (a step-parent may not be, so it is only a warning).
3. **Living and eating together**: everyone, or separate homes and food groups. Adding or removing
   a person asks these again.
4. **Income**, 5. **Expenses**, 6. **Resources**: one entry per source, or none. Choosing "By the
   hour" asks for the paid hours a week, and the amount becomes the pay for one hour. The form says
   how to enter hours that change from week to week: the average of the last four weeks, or what
   the person expects from now on ([the sources](snap-application.md)).
7. **Review and submit**. Afterwards the form shows the number of the application and, to those who
   can decide it, a link to the [decision](snap-result-view.md).

## Entered data stays in memory

- The draft is React state in `IntakeProvider`. It is never written to web storage, the URL, the
  TanStack Query cache or the console. Autocomplete and spellcheck are off, because a browser may
  store or send what is typed.
- The provider sits above the routes, so the browser's Back button doesn't lose the draft. It is
  keyed by user, so signing out and the 15-minute idle lock erase it. Reloading erases it too, and
  the browser warns first. Save and resume is #42.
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

## What contract v1 cannot record

The form doesn't invent fields for these; where it matters, it tells the user.

- **A citizenship status the person doesn't want to give.** Every person needs one.
- **Shared ownership** of a resource, and what is owed on it.
- **Who an expense is for** (dependent care, medical costs), and self-employment costs.

## Choices

The lists in `snapApplications.ts` are copies of the API's enums. When an enum changes, change the
list and both locale files; a test checks that every choice has a label.
