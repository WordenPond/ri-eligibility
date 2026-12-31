# End-to-end tests

Tests in `e2e/` drive the whole running system in Chromium and Firefox, as a person would, and
record a **video of every test** (#290, [ADR 0014](../adr/0014-browser-tests.md)).

```bash
make deploy-local && make e2e     # the production images
make up && make e2e-dev           # the dev stack
make e2e ARGS="--project=firefox -g SNAP"   # some of them
```

**To review a run,** open `e2e/playwright-report/index.html`: each test with its result, video, last
screenshot and trace. The next run replaces it. None of it is committed.

**On GitHub** they run only when a person starts them: Actions tab, "Browser tests", "Run workflow",
and the branch. Or `gh workflow run browser-tests.yml --ref <branch>`. Pull requests don't run them and
no merge waits for them (the project owner, 2026-12-28). Chromium and Firefox run at once, each against
production images it builds and secrets it makes for that run. The result lines are in the run's
summary. The report is its artifact `browser-tests-<browser>`, kept 14 days: unpack it and run
`npx playwright show-report <folder>`, or open its `index.html` (traces need the first). Anyone signed
in to GitHub can download it, so it is uploaded only once the scan below found it clean.

## What is tested

| File | Journey |
|---|---|
| `sign-in.spec.ts` | Eight kinds of user sign in with a password and a code, see their role and menu in English and Spanish, and sign out. Nothing stays in web storage, and the provider's session ends |
| `snap.spec.ts` | A worker files a SNAP application, decides it, reads the notice and records it as given, in English and in Spanish |
| `snap-answers.spec.ts` | A worker records what the decision still needs, which then waits for proof, then the proof, which brings the approval |
| `medicaid.spec.ts` | MSP, EAD and LTSS, each for a couple: apply, find it in the list, decide, open the decision |
| `keyboard.spec.ts` | An EAD application filed, decided and denied without a mouse. At every Tab the focus has to be visible |
| `manual.spec.ts` | The policy manual, its figures and its rules, each with the independence notice, without signing in |
| `reports.spec.ts` | A supervisor asks for the FNS-366B, the page says it is being counted, and shows it once the `reports` worker has counted it (#399) |

**In every test:** an error in the browser's console, a script that throws, or something the content
security policy blocks fails it. axe checks each page visited (WCAG 2.1 A and AA).

**Not yet:**
- A Medicaid approval: the forms can't take every answer these programs need yet, so their decisions
  say that answers are missing. MAGI has no pages of its own yet (#48).
- A Social Security number recorded after filing. The test says that the person applied for one: the
  generated numbers are the same in every run, and a number can be on one person's record only.

## Rules

- **Synthetic people only,** from `api/tests/fixtures/synthetic/households.json` (`lib/households.ts`).
- **No password in a recording.** A trace keeps everything typed. `session.setup.ts` signs worker1 in
  once without a trace, and the journeys go on from that session. A test that types a password sets
  `trace: 'off'` and types it with `signInAs`: Playwright titles a `fill()` with its text, and the
  report prints titles. On video the password shows as dots, which `signInAs` checks. After each run
  `scripts/e2e_scan.py` looks through the report, archives included, and fails if either secret is there.
- **A trace still holds the tokens and the session cookie of its run.** They are a synthetic user's, and
  no use once that stack's session ends (15 minutes idle).
- **Find things by role and label,** with `wordsOf(language)`, never by CSS class or a copied text.
- **A code is good once.** When both browsers sign in the same user, one waits up to 30 seconds.
- **Each test files its own application,** so tests run together. They stay in the database of the stack
  tested: `make reset-local` clears it, with everything else in it.
- **One at a time,** as two slow each other down on a laptop. On a faster machine: `E2E_WORKERS=4 make e2e`.
- **No retries.** A test that fails sometimes is fixed, or what it found is.
