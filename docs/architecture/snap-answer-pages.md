# Pages for answers and proof

Issue #124. The browser side of [recording answers and proof](snap-answers.md): after a decision says
what is missing, a worker records it here and decides again. In English and Spanish.

Code: `frontend/src/pages/AnswersPage.tsx`, `frontend/src/record/` and
`frontend/src/lib/snapAnswers.ts` (typed client). Tests: `AnswersPage.test.tsx`, `draft.test.ts`.

## Pages

Both need `evidence:record`. Anyone else is told why they can't use them, and gets no link to them.

| Page | Reached from |
|---|---|
| `/determinations/:determinationId/answers/:item?` | Each open fact on the [result page](snap-result-view.md). `item` is its place in the decision, such as `needed-2` |
| `/snap/applications/:applicationId/answers` | The page that decides an application. It goes by the latest decision |

Each page shows what the decision still waits for, what is on record with what can be done about it, and
a way to record something nobody asked for. A missing answer opens its form at once. A fact to verify is
shown in the list, where the ways to prove it are.

Open facts stay in the order the API gives them. It doesn't say which one would help the household
most, so the page doesn't guess.

## One form for every request

`questions.ts` has every question of every request as a table, and `AnswerForm` draws any of them. A new
question needs a row there and its words in both locale files. `ProofForm` does the same for the four
requests about a record. The fields are the ones of the [intake form](snap-intake-form.md), in
`frontend/src/components/fields.tsx`.

- The questions that the decision waits for come first. The others on the same record are folded away.
- **Nothing is chosen beforehand.** What is on record is written next to the question, not filled in. So a
  form sends only what somebody entered.
- **"Nobody knows yet" is a choice for every open question,** and never sent as a "no". If an answer is on
  record, it clears it. Where the API can only correct an answer, the choice isn't offered.
- An answer can be taken back, which leaves the question out again.

## Fair to the household

- The texts are plain and blame nobody. "Another source has different information", and never that
  somebody failed or that something is a discrepancy.
- Every form says that an open question is not a "no".
- Where proof is needed, the page says that the State has to help a household that is working with it,
  and to accept any reasonable document (7 CFR 273.2(f)(5)(i)).
- **Contradiction:** the household gets a chance to explain first (273.2(f)(4)(iv)). Recording it turns
  nobody down by itself.
- **Match in the disqualification records:** it stops nobody before it is verified, and the household can
  contest it (273.2(f)(11)(ii)). The page says so wherever an unverified match is shown or entered.
- **Ruling something out:** the page asks the worker to talk with the household first. That is advice; no
  source is cited for it.
- **Including a foster child or a boarder** is the household's choice (273.1(b)(3), (4)). The form always
  asks, says neutrally what a yes does, and reminds the worker until there is an answer. So does the list.
  A decision takes a question that nobody asked for a "no" (#160). So if it left out such a person, the
  result page reads the records and says when the household was not asked. That read is audited, and
  happens only then and only for those who can record the answer. If it fails, the page says that too.
- **Board for a foster child.** A decision asks if it is paid, although a foster child counts as a boarder
  whatever is paid (273.1(b)(4)), and takes a "no" for a member of the household. The form has to ask it
  too, and warns beside the question until the rule is fixed (#160).
- **Living or eating with the applicant, said of the applicant,** has words of its own. The applicant always
  lives in their own home, so the form only offers to confirm it. Whether anyone eats with the applicant
  is asked as that. If nobody is on record, the form leads to the same question for the others, because the
  API takes a "yes" only there.
- Kinds of places and programs are never named. A stay is told from another by its dates only, and a
  living arrangement that the form doesn't offer is shown as "Another answer, not named here".

## Proof

The rules for this are the API's: [What is proved stays proved](snap-answers.md#recording-an-answer).

- The form asks whether there is proof. "Not yet" is an ordinary answer. A form that only takes an answer
  back doesn't ask.
- **What is proved is never asked for again.** A record that isn't verified as a whole names the answers
  that are proved already (`proved`) and those that aren't. A verified one names those taken on the
  household's word (`without_proof`).
- On a record that isn't verified, the worker can say that there is proof of what was entered, or also of
  everything else on it that isn't proved yet.
- **A contradiction is settled answer by answer.** The page says which answers still need proof.
- **When an answer needs proof beside others that are proved** (`proof_on_record`), what was typed stays and
  the worker chooses: keep the proof and decide now, which comes first; add its proof; or record it now
  and wait for its proof. Each says what it does to the decision. `wait_for_proof` is sent only by the
  button for it.
- **A report that waits for its proof can be taken back,** so that the earlier proof counts again. The list
  of open facts offers it and names the answer, also where the decision waits for something proved beside
  it. The page that decides says that leaving out what isn't verified leaves out
  whole records (#155), so to do this first.
- Before an income, bill, home or resource that is verified is changed without proof, the form warns that
  it will have to be proved again.
- A resource is proved with its value, what is owed and its owners together, so its own form does it. The
  form says that "cannot get at it" needs proof too.

## Errors

- An error is shown by its `type`, next to the field that `loc` names, and in a summary that gets the
  focus. One that the page doesn't know, or that names no field on it, is shown in the summary with the
  API's own words.
- **`record_changed`:** the page reads the records again and keeps what was typed, so both can be compared.
- After a lost connection or a 5xx, the page says that it can't tell whether the answer was recorded, and
  reads the records again.

## People's data

- **The Social Security number** goes from its field into the request. It is never in React state. The
  field is emptied when the request is sent, so after an error it has to be typed again.
- A draft is React state in the open form. It is gone after recording, leaving the page, signing out or
  the idle lock. The browser warns before it closes or reloads the page.
- Addresses contain only ids of applications and decisions, and the place of an open fact.
- The records are read once, and again after each request, because it can touch several. Each time is a
  disclosure in the audit log.

## Not covered yet

- What a resource is used for, and the costs of rental income (#148). The page says that they can't be
  recorded yet.
- Adding or ending an income, bill, resource or person. Only what is on record can be corrected.
- Correcting a change that was recorded for a later date, because the records don't list it.
- Deciding for a later date (#149). The page says when an answer is only for a later decision.
- **A review of the wording.** An AI drafted it in both languages, and nobody has checked it (#137).
