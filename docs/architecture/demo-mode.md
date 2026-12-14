# DEMO MODE

Issue #136. Code: `demo_mode` in `api/app/core/config.py`, `ParameterSet` in `api/app/params/`,
`api/app/services/` (`determinations.py`, `snap_determinations.py`, `notices.py`),
`api/app/demo.py` and `frontend/src/components/Demo.tsx`. Migration `0015`.

An AI drafted every SNAP figure, and nobody has reviewed any of them yet. A draft must never decide
a real application ([parameters.md](parameters.md)), so normally the system refuses to decide. In
DEMO MODE it decides with drafts too, and says so wherever the decision is shown. This is for trying
out the rules until people have [reviewed the content](../review/README.md).

## Where it is on

`DEMO_MODE` is off unless it is set, and the API doesn't start with it in production. The two stacks
for made-up data set it: `make up` and `make deploy-local`. To see how they work without it:
`DEMO_MODE=false make deploy-local`.

## What it changes

| | In DEMO MODE | Otherwise |
|---|---|---|
| A decision that needs a draft figure | Made and recorded. It is a **demo**, for good | Refused: 409 `parameters_not_reviewed` |
| A decision with reviewed figures only | Made as usual, without a label | The same |
| The notice of a demo | Given, with the label | Refused: 409 `parameters_not_reviewed` |
| The notice of another decision, if the notice itself needs a draft figure | Given, with the label | Refused: 409 `parameters_not_reviewed` |

- **A demo makes nobody eligible.** It records no eligibility segment, and `grant` refuses to.
- **A demo stays one.** `determination.draft_parameters` lists every draft figure that was used, and
  a determination can't be changed. After a review, decide again. The list can be longer than what
  the explanation shows, which leaves out figures that only told what doesn't apply.
- **Demos and real decisions are kept apart.** A notice says what changed since the first approval. A
  demo doesn't count as one for a real decision, nor the other way around.
- **Replay** uses the same drafts again, whatever the setting.

## The label

**DEMO MODE**, or **MODO DEMO** in Spanish:

| Where | What it marks | In the API |
|---|---|---|
| A banner on every page, also before anyone signs in | The system | `demo_mode` in `GET /healthz` |
| The result of a decision, and each draft figure in its explanation | The decision, the figure | `demo`, `draft_parameters` |
| The list of earlier decisions on an application | Each such decision | `demo` |
| The first line of the notice | The decision | `demo`, `disclaimers` |
| Each draft figure in the [policy manual](policy-manual.md) | The figure | |
| The API documentation and the start of its log | The system | |

The banner needs an answer from `/healthz`, so it is missing while the API can't be reached. The
other marks come with the decision or the notice itself.

**The label is about figures only.** Rules, golden cases and words are drafts as well, but a decision
loses its label as soon as every figure it used is marked as reviewed. That's why the reviewers'
instructions leave the figures for last.

## Example decisions

An application that someone files by hand usually ends with "answers are missing" first: the form
can't take a Social Security number, and leaves open what nobody knew. So a worker
[records the rest](snap-answer-pages.md) and decides again.
`make demo` does that for you (on the development stack, `make demo-dev`). It files applications for
nine generated households, records the other answers as a worker would, decides, and prints a link to
each decision:

| Result | Household |
|---|---|
| Approved | A couple with two children |
| Approved for the child only | Parents whose immigration status doesn't qualify |
| Approved, with expedited service | Someone homeless without income |
| Approved for 36 months | An older couple with savings, authorized a TANF-funded service |
| Denied | Two siblings with income over the limits |
| Denied | A student who works 15 hours a week |
| Not decided | Someone whose proof is missing |
| Approved for a month or two, before everything is verified | Someone in the same situation, whose identity is verified |
| Not decided | A family with answers missing |

Sign in as `worker1` to open them, or find the application at `/snap/applications` and open its
decisions from there ([snap-application.md](snap-application.md#listing-decisions-on-an-application)).
Every run makes new ones.

## When the review is done

1. The figures are marked as reviewed. From then on, decisions have no label.
2. Set `DEMO_MODE` to `false` in both Compose files. The banner goes away.
