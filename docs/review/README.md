# Instructions for the human reviewer

An AI drafted all the SNAP content of this project: the figures, the rules, the test cases, and the
words of the notices and screens. **No person has checked any of it yet.** Until then the system
labels its decisions [DEMO MODE](../architecture/demo-mode.md).

These instructions say what to check, against what, and how to record it. The review is tracked in
[#137].

**Who is needed**
- **A policy reviewer** who knows SNAP in Rhode Island, for everything in English.
- **A fluent Spanish reader** who knows the words Rhode Island agencies use, for the Spanish in steps
  4 and 5.
- **Someone who works with the repository,** to start the system and
  [record the results](#recording-the-results). The reviewers don't have to program.

## Before you start

- **Read the law itself, not our summary of it.** The same AI wrote the rule, the test case and the
  source check, so one misreading can be in all three. A case that passes shows only that the rule
  does what the case says.
- **Look for anything newer.** The content is from December 2026. Federal figures change every
  October 1, and Rhode Island's rule and federal guidance change in between. One change was already
  proposed: a [federal rule](https://www.govinfo.gov/content/pkg/FR-2026-11-10/html/2026-22936.htm)
  that would limit categorical eligibility to households that receive TANF assistance.
- **Use made-up people only.** Never enter or write down anything about a real person.
- **Your sign-off will be public.** Sign with a role, such as "Rhode Island SNAP policy reviewer", or
  with your name if you agree to that.

**The review packet** has all of it as spreadsheets, with a column for each answer, plus the sample
notices and the policy manual. Whoever works with the repository makes it with `make review-packet`
and sends `build/review-packet.zip`; start with its `README.txt`. It is made fresh from the
repository each time, so write corrections in its columns or in [#137], never into a copy of a file.

Everything can also be read on GitHub. To see the system at work as well, start it
[on a computer with Docker](../../README.md#local-deployment-for-human-testing):

```bash
make deploy-local                            # http://localhost:8080
make demo                                    # example decisions, with a link to each
grep DEPLOY_TEST_USER_PASSWORD .env.deploy   # the password
```

Open a link and sign in as `worker1`. The page leads back to the decision. The policy manual, with
every figure and rule in words, is at `http://localhost:8080/manual/`.

## What to check

Take the steps in this order. An answer in step 1 can change what comes after it.

| Step | What | How much |
|---|---|---|
| [1](#1-open-questions) | Questions that the sources leave open | About 80 |
| [2](#2-figures-and-golden-cases) | Figures (limits, deductions, deadlines) and golden cases (made-up households and what the rules must decide) | About 65 and 350, in 8 batches |
| [3](#3-the-rules-in-words) | The rules in words | 18 |
| [4](#4-the-notices) | The notices of approval, denial, change and a check for lost benefits, in English and Spanish | 42 samples |
| [5](#5-the-screens) | The words on the screens, in English and Spanish | About 1,900 |
| [6](#6-what-is-missing) | What the system doesn't do yet | 3 lists |

### 1. Open questions

Decide each one, or ask the State. Say which source settles it.

- [C1 to C21](../architecture/snap-review.md#questions-for-a-person-to-decide) in the checklist. Start
  with C19, which the project owner decided on 2026-12-17: every household has the TANF-funded
  service, as USDA's chart says. Confirm it or say why not. It decides whether some households are
  denied or get benefits, and the proposed federal rule above would change it.
- The interpretations behind
  [decisions](../architecture/snap-determination.md#interpretations-to-confirm) and
  [notices](../architecture/snap-notice.md#interpretations-to-confirm), and
  [when a change takes effect](../architecture/snap-changes.md#interpretations-to-confirm). The one that could matter
  most: RICR §1.5.6(A)(1)(c) says that leaving out a member may not raise the allotment. The rules
  don't apply that.
- The [policy issues](https://github.com/WordenPond/ri-eligibility/issues?q=is%3Aissue+label%3Aneeds-policy-research+label%3Aprogram%3Asnap).
  None is open as of 2026-12-17. Each closed one says where its answer went, and what is still open
  from them is among C1 to C21.

Some USDA memos couldn't be opened automatically. The checklist
[lists them](../architecture/snap-review.md#could-not-be-retrieved). Open them in a browser first.

### 2. Figures and golden cases

Work through the [checklist](../architecture/snap-review.md#checklist) batch by batch: first the
figures, then the cases that rest on them.

**Figures.** The manual shows each one as a table with its source. Check that:
- the amount is right, for each household size;
- it applies from the date given, and nothing newer replaces it;
- the link leads to a source that says so.

**Golden cases.** The heading of each table links to the file with the cases. For each one:
1. Read the household's facts (`input`) and the law it cites (`source`).
2. Work out the result yourself.
3. Only then read what the case expects (`expect`).

Take most time for the cases marked **conflict**, **fixed** or **new**. Is a common situation missing?
Write it down as well, with the result you expect.

To read a file: `*ana` stands for what follows `&ana` near the top. What follows a `#` is a remark,
often the arithmetic.

### 3. The rules in words

Open "Rules", then "SNAP" in the manual. Does each description say what the law says? Does each
reason code fit the cases it is used for?

### 4. The notices

Read the [sample notices](../../api/tests/fixtures/notices/) as a household would. The
`restoration-*` samples are a worker's check for benefits lost in a past month (7 CFR 273.17;
218-RICR-20-00-1 section 1.19, #171), not an approval, denial or change of a current application.
Then check:

- **Complete:** does it have what the law asks for (7 CFR 273.10(g)(1), 273.13(a)(2), 273.15(f))?
- **Clear:** would the household know what was decided, why, and what to do next?
- **Spanish:** does it say the same as the English, in plain words that agencies here use?

Each text is in [`api/notices/snap/v1.yaml`](../../api/notices/snap/v1.yaml), English above Spanish,
with the law it rests on. Words in `{braces}` are filled in by the system. Three denial reasons are in
no sample, so read them there: `SNAP-HH-RESIDENCE`, `SNAP-HH-BOARDER` and `SNAP-NO-BENEFIT`.

### 5. The screens

`make words` writes every text to `build/words.csv`, with the Spanish beside the English and a column
for corrections. Open it in a spreadsheet. To see the texts in place, change the language at the top
of any page.

The first part of a key says where a text is: `intake` is the application form, `decide` and `result`
are the decision, `record` is where answers and proof are recorded, `explain` is how the decision came
about, and `notice` is the page around a notice. Leave words in `{{double braces}}` as they are.

### 6. What is missing

Is anything missing from these lists, and which gaps would do the most harm?

- [What a decision doesn't check](../architecture/snap-determination.md), such as residency, identity
  and the interview, and
  [which provisions aren't covered](../architecture/snap-determination.md#not-covered-yet)
- [Notices](../architecture/snap-notice.md#not-covered-yet)
- [Screens](../architecture/snap-result-view.md#not-covered-yet), and
  [those for answers and proof](../architecture/snap-answer-pages.md#not-covered-yet)

## When something is wrong

Write down what is wrong, what is right, and the source with its section. Put it in [#137] or in an
issue of its own. If sources disagree, say so instead of choosing. Such an issue gets the label
`needs-policy-research`.

## Recording the results

This part is for whoever changes the files. **Mark only what a person has signed off, and never on
your own.** That goes for an AI in particular.

Make the corrections first, each with its source, then the marks. Use one pull request for each batch
and link the sign-off in it.

| Reviewed | Record it |
|---|---|
| A question or interpretation | The answer and its source, in the list it comes from, and a row in [decisions.md](../decisions.md) with who decided. Close its issue |
| A golden case | `provenance: reviewed` and `approved_by`, in the case |
| The notices | The same two lines at the top of `v1.yaml`. Then run `docker compose exec api python -m tests.notice_samples`: the samples lose the line that says nobody has checked the wording |
| Rules in words, screens, gaps | Say so in [#137]. No file keeps a mark for them |
| A batch of the checklist | Tick its rows and fill in "Reviewed by" |
| A figure, **last of all** | The same two lines, in each dated value |

```yaml
    provenance: reviewed
    approved_by: Rhode Island SNAP policy reviewer
```

This marks every draft in the files you name:

```bash
sed -i 's/^\( *\)provenance: llm-draft$/\1provenance: reviewed\n\1approved_by: Rhode Island SNAP policy reviewer/' \
  api/golden/snap/allotment.yaml
```

Then run `make check`, and `make deploy-local` to load the changes.

**Why the figures are marked last:** the label DEMO MODE depends on them alone. Once every figure that
a decision uses is marked, the decision has no label, whatever is still open elsewhere.

## What changes after the review

- New decisions have no label. Earlier ones keep theirs.
- `DEMO_MODE` can be switched off, which removes the banner
  ([how](../architecture/demo-mode.md#when-the-review-is-done)).
- **The system is still not ready for real households.** The gaps of step 6 remain, hosting is
  undecided (#10), and it stays an independent project, not a State system.

## Not part of this review

The Medicaid rules (MAGI) and the federal figures are drafts too. No decision uses them yet, and they
have no checklist. They need the same review before one does.

[#137]: https://github.com/WordenPond/ri-eligibility/issues/137
