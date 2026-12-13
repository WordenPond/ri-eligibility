# Policy manual

Issue #27. Code: `api/app/manual/`. Served at `/manual/` in the local deployment.

A static website for people who review policy but don't read code. It is generated from the
same sources the system runs on, so it can't drift from them.

| Section | Built from | Shows |
|---|---|---|
| Figures | `api/params/` | One decision table per figure (DMN-style). There is a row per effective period and a column per key, such as household size or region. Each row has its citation link and whether it is a **draft**, marked [DEMO MODE](demo-mode.md), or **reviewed** (and by whom). |
| Rules | The rule registry (`app/rules/programs/`) | Rules by program, each with its versions and effective periods, the date it is judged on, its citation, the description from its docstring, its reason codes and its golden cases. |
| Golden cases | `api/golden/` | Each case's expected outcome and reason codes, the source of the expectation, and its review status. |

Every page states that the manual is independent and not an official publication of the State,
CMS or FNS. People who review the content find it in their
[instructions](../review/README.md).

## Building and viewing

- `make manual` writes the site to `build/manual/` (git-ignored); open `build/manual/index.html`.
- `make build` (and so `make deploy-local`) generates it from the API image, with the release
  commit in the footer. It passes the site to the web image as the `manual` build context, and
  nginx serves it at `/manual/`.
- The pages have no JavaScript and load nothing from elsewhere. The manual's Content Security
  Policy is `default-src 'none'; style-src 'self'`, stricter than the app's.
- Generation is deterministic: the same inputs give byte-identical pages, so changes can be
  diffed.

## Writing rules for the manual

A rule's docstring is its manual entry: the first line is the title, and later paragraphs
are the description. Write them in plain language for a policy reader. Reason code meanings
appear verbatim, as they also drive notices.

## Not yet

- Spanish. The manual is for policy reviewers; the applicant-facing app is bilingual.
- Search. Pages are grouped by program and by parameter folder.
