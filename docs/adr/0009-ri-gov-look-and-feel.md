# 0009. Look and feel after the RI.gov portal, without State marks

- Status: Accepted by the project owner (2026-12-27)
- Date: 2026-12-18

## Context

Issue #288 asks for the web front end to follow the State of Rhode Island's branding. No current,
public RI brand or style guide could be found (research comment on #288). The only public State
guide is RI.gov's 2006 "Agency Web site Guidebook". RI.gov's policy says "All images and standards
belong to the state of Rhode Island and cannot be used without the express consent of the State of
Rhode Island" (https://www.ri.gov/resource/accessibility/). R.I. Gen. Laws § 11-15-4 bars using the
state seal or coat of arms, or an imitation of them, for commercial purposes.

The project is independent and not a State product (CLAUDE.md; README). Every page says so, and a
site that takes SNAP applications must not be mistaken for the State's.

The portal's live styles were recorded instead, in `docs/style-guides/ri-gov/` (colors, type,
components and contrast, observed 2026-12-18). Seven of the portal's color pairs fall short of
WCAG 2.1 AA.

## Decision

Option 1 of #288: **look and feel only.**

- The app and the policy manual take the portal's colors, type and header and footer treatment as
  Tailwind 4 theme tokens (`frontend/src/index.css`) and as the manual's `STYLE`.
- Any portal value that fails WCAG 2.1 AA in the way we use it is darkened until it passes, and the
  observed value is recorded beside it. Links stay underlined.
- No State seal, coat of arms, logo, image or official agency name. Every "independent, not a State
  site" notice and its tests stay unchanged. The `demo` label keeps its own purple, so nothing in
  the palette can be mistaken for it.
- The sign-in pages use a CSS-only Keycloak login theme, `keycloak/themes/ri-eligibility`, on top of
  Keycloak's own (`keycloak.v2`), with the same values. The markup stays Keycloak's. The header shows
  the realm's display name, which says the project is independent.

## Consequences

- The app looks related to RI.gov while saying plainly that it is not the State's.
- Before a public deployment, ask the State whether colors and type count as "standards" under its
  policy. If the State says no, revert to neutral tokens; only `index.css`, the manual's `STYLE` and
  the Keycloak theme's stylesheet carry the values.
- Agency sites (dhs.ri.gov and others) use a different template that wasn't recorded. If the State
  supplies its digital style guide, it replaces the observed values.
- Moving to full branding (options 2 or 3 of #288) needs the State's written permission and a new
  ADR.
