# Style guides

Visual style references for the web front end and the policy manual, kept for future work. Each
guide records where its values came from and when. The app never imports these files: the values it
adopted live in `frontend/src/index.css` (Tailwind 4 theme tokens), the manual's `STYLE`
(`api/app/manual/__init__.py`) and the sign-in theme
(`keycloak/themes/ri-eligibility/login/resources/css/ri-eligibility.css`). Change all three together.

| Guide | What it is | Used by |
|---|---|---|
| [ri-gov/](ri-gov/README.md) | RI.gov portal styles as observed on 2026-12-18: colors, type, components and WCAG contrast, as CSS tokens (`ri-gov.css`) with a preview page (`specimen.html`) | App, policy manual and sign-in pages (`keycloak/themes/ri-eligibility`), darkened where needed for WCAG AA ([ADR 0009](../adr/0009-ri-gov-look-and-feel.md), #288) |

## Adding or updating a guide

- One folder per guide, with a `README.md` giving the source URLs, the date observed or published,
  the method, and a contrast table for every text and background pair.
- No State seal, coat of arms, logo or image, and nothing that would make this independent project
  pass for a State site (ADR 0009).
- Record a newer observation or a published version as a new dated section or folder. Keep the old
  values, so a change in the app can be traced to its source.
- When the app adopts a value that fails WCAG 2.1 AA, darken it in `index.css` and note the observed
  value beside it.
