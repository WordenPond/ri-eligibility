# 0014. Browser tests with Playwright in TypeScript

- Status: Accepted by the project owner (2026-12-28)
- Date: 2026-12-27

## Context
Issue #290 asks for tests that drive the whole system in a real browser and leave a video of each.
Until now one Python script signed in, and nothing followed an application across pages. The
choices were `@playwright/test` (TypeScript) and pytest-playwright (Python).

## Decision
**`@playwright/test`, in its own package at `e2e/`.**

- It records videos, traces and screenshots, and links them in one HTML report, with nothing to
  build. With pytest that report would be ours to write.
- The tests read the app's own locale files, so they find things by what a person reads, in English
  and Spanish.
- A package apart from `frontend/` keeps the browsers out of the app's build and its checks.
- It runs in Playwright's image, as Node isn't installed on the host.

## Consequences
- Its version stands in `e2e/package.json` and in the Makefile's image. They have to move together,
  and a run stops at once when they don't.
- `make tmsis-layout` still uses Playwright's Python image. It reads a CMS page and tests nothing.
- CI doesn't run these tests yet: see [end-to-end-tests.md](../architecture/end-to-end-tests.md).
