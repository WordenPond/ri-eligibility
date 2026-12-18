# RI.gov portal styles, as observed

Issue #288. File: [`ri-gov.css`](ri-gov.css) (tokens and base styles). Preview:
[`specimen.html`](specimen.html), opened locally in a browser.

**Reference.** Nothing in the app imports these files; the app and the policy manual carry the
values they adopted, with accessibility fixes, in `frontend/src/index.css` and the manual's `STYLE`
(ADR [0009](../../adr/0009-ri-gov-look-and-feel.md)). They record what the State's portal
looks like today so that #288's scope decision can be made with real values in hand. They contain
no State seal, coat of arms, logo or image. Using the State's look in this project is still open
(see [Using this](#using-this)).

## Source

- Page: https://www.ri.gov/, fetched 2026-12-18.
- Stylesheet: https://www.ri.gov/styles/portal2016/css/portal.min.css (196 KB, "portal2016"), fetched
  the same day.
- Method: the stylesheet was read rule by rule. Where a property is set more than once, the value
  recorded is the one the live page ends up with, checked against the classes the home page actually
  uses. The file also carries the Foundation 5 framework's defaults (`#008cba` links, `#f04124`
  alerts); the portal overrides those, so they are left out.
- Not covered: agency sites (dhs.ri.gov, eohhs.ri.gov and others) run a different template and
  refused automated requests (HTTP 403). DHS runs SNAP, so its template may matter more than the
  portal's. Its values need to be taken from a browser by a person.
- No public, current RI brand or style guide was found (see the research comment on #288). These
  values are what the portal does, not a published standard.

## Palette

| Token | Value | Where the portal uses it |
|---|---|---|
| `--rigov-navy-900` | `#071e35` | Breadcrumb hover, text shadows |
| `--rigov-navy-850` | `#141741` | Footer, dark panels, start of the header gradient |
| `--rigov-navy-800` | `#112d46` | Home page buttons, panel titles, search box |
| `--rigov-navy-700` | `#03355e` | Header bar (fallback), `h4` text and rule |
| `--rigov-navy-650` | `#0f3b61` | Headings |
| `--rigov-navy-600` | `#273d67` | Dark button |
| `--rigov-blue-700` | `#06478c` | Links |
| `--rigov-blue-600` | `#315273` | Section subheaders |
| `--rigov-blue-400` | `#5496d7` | Light button |
| `--rigov-blue-200` | `#9dc1d8` | Home button border |
| `--rigov-blue-100` | `#a8b7c5` | Hairlines |
| `--rigov-teal-600` | `#12768e` | End of the header gradient, home subheaders |
| `--rigov-teal-500` | `#18899e` | Breadcrumbs, search band |
| `--rigov-coral-500` | `#eb5052` | Link hover |
| `--rigov-orange-500` | `#f15a23` | Button hover text |
| `--rigov-amber-600` | `#c87d09` | Alerts |
| `--rigov-green-500` | `#69aa6f` | Mega-menu headings |
| `--rigov-yellow-200` / `-100` | `#f7f39b` / `#faf8c1` | Feature callout gradient |
| `--rigov-ink` | `#222527` | Body text |
| `--rigov-gray-800` … `-50` | `#303030` … `#eceded` | Panel text, copyright bar, footer links, rules, panels |

The header is a left-to-right gradient from navy `#141741` to teal `#12768e` (at 78%), 80px tall.

## Typography

| Element | Family | Size | Weight | Line height |
|---|---|---|---|---|
| Body | browser `sans-serif` | 1rem | 500 | 1.7 (tracking 0.01em) |
| h1 | "Open Sans", Verdana, Helvetica, sans-serif | 1.75rem | 600 | 1.5 |
| h2 | same | 1.5625rem | 600 | 1.5 |
| h3 | same | 1.4375rem | 600 | 1.5 |
| h4 | same | 24px, navy, 2px navy underline | 600 | 1.5 |
| h5 | same | 16px, uppercase | 600 | 1.5 |
| Footer menu | inherited | 12px, uppercase | 500 | — |

The portal names Open Sans but never loads it (no `@font-face`, no font service), so on most
machines headings render in **Verdana** (Windows) or **Helvetica** (macOS). Icons are Font Awesome
4.3.

## Shape and layout

- Corner radius 5px (3px on small controls); drop shadow `0 5px 5px rgba(84,84,84,.45)`.
- Breakpoints (Foundation 5): 641px, 1025px, 1441px; the desktop navigation switches at 1170px.
- Link and button transitions: 0.3s.

## Contrast (WCAG 2.1)

Checked for each pair the portal uses. AA needs 4.5:1 for normal text, 3:1 for large text and for
focus indicators.

| Pair | Ratio | Result |
|---|---|---|
| Body text `#222527` on white | 15.42 | AA |
| Headings `#0f3b61` on white | 11.55 | AA |
| Links `#06478c` on white | 9.18 | AA |
| Subheaders `#315273` / `#12768e` on white | 8.12 / 5.24 | AA |
| White on footer `#141741` | 17.09 | AA |
| Footer links `#d4d4d4` on `#141741` | 11.53 | AA |
| White on home buttons `#112d46` | 14.12 | AA |
| White on dark button `#273d67` | 10.77 | AA |
| **Link hover `#eb5052` on white** | 3.62 | Large text only |
| **White on breadcrumbs `#18899e`** | 4.11 | Large text only |
| **Button hover `#f15a23` on `#112d46`** | 4.19 | Large text only |
| **White on alerts `#c87d09`** | 3.28 | Large text only |
| **White on light button `#5496d7`** | 3.12 | Large text only |
| **Mega-menu headings `#69aa6f` on white** | 2.77 | Fails |
| **Focus color `#7cbbec` on white** | 2.06 | Fails (needs 3:1) |

The app must meet AA (IR.md §3; the axe checks in `make fe-check`). If these tokens are adopted,
the seven bold pairs need darker values first. The tokens record the portal as it is and are not
corrected here.

## Using this

ADR 0009 takes option 1 of #288, look and feel only: these values, with the failing pairs
corrected, as Tailwind 4 theme tokens. No seal, logo or State images, and every "independent, not a
State site" notice stays. Full branding would need the State's written permission and a new ADR.

RI.gov's policy says "All images and standards belong to the state of Rhode Island and cannot be
used without the express consent of the State of Rhode Island"
(https://www.ri.gov/resource/accessibility/). It is not settled whether colors and type sizes count
as "standards" in that sense. Ask the State before shipping option 1 to the public.
