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

## What is tested

| File | Journey |
|---|---|
| `sign-in.spec.ts` | Eight kinds of user sign in with a password and a code, see their role and menu in English and Spanish, and sign out. Nothing stays in web storage, and the provider's session ends |
| `snap.spec.ts` | A worker files a SNAP application, decides it, reads the notice and records it as given, in English and in Spanish |

**In every test:** an error in the browser's console, a script that throws, or something the content
security policy blocks fails it. axe checks each page visited (WCAG 2.1 A and AA).

**Not yet** (#290): proof and answers after filing, the Medicaid programs, the policy manual, a
journey by keyboard only, and running in CI.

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
