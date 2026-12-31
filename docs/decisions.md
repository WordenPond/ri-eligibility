# Decisions made by people

Every decision a person has made about this project is listed here, and only here in full. Other
documents, code comments and pull requests may repeat one with its date; if they differ from this
page, one of them is wrong and has to be corrected.

**Who decided:** the project owner, unless a row says otherwise. An AI writes this page. It records
what a person said, and never enters a choice of its own as a person's decision. What it settled
itself from a standing rule is in [its own list](#settled-by-the-standing-rule), until a person
confirms it.

**A decision is not a review.** Figures, cases and wording stay `llm-draft` until a reviewer signs
them off ([instructions](review/README.md)).

## Standing rules

| Date | Rule | Where it applies |
|---|---|---|
| 2026-12-27 | **Favor the applicant.** Where the law leaves room, sources disagree, or a text can be read two ways, take the reading that is better for the applicant or household, and cite both. It never overrides what the law clearly says. The project already worked this way (#152, #233) | Everything: rules, forms, notices, deadlines, reports |
| 2026-12-27 | **Record every human decision in one place,** this page, in the pull request that acts on it | Everything |

## Decisions

### Eligibility rules

| Date | Decision | Details |
|---|---|---|
| 2026-12-16 | A month without known paydays has the fewest it can: four weekly, two biweekly or semimonthly. Less frequent payments are spread over their months (#233) | [msp-application.md](architecture/msp-application.md) |
| 2026-12-17 | SNAP question C19: every household has Rhode Island's TANF-funded service, as USDA's chart says. A policy reviewer should confirm it | [snap-review.md](architecture/snap-review.md), [review instructions](review/README.md) |
| 2026-12-17 | The parents' 136% standard of 2018 to 2025 is kept as the State applied it | [magi.md](architecture/magi.md) |
| 2026-12-17 | Sorting children into the poverty-level bands adds the 5% disregard. For pregnant people, 190% is measured without it and includes exactly 190%; that decides funding only | [magi.md](architecture/magi.md) |
| 2026-12-17 | The first MAGI application: up to 12 people, income as it is paid, and kinds of income whose treatment needs facts nobody was asked are refused, not guessed at | [magi-application.md](architecture/magi-application.md) |
| 2026-12-17 | MAGI income becomes monthly by exact arithmetic (52/12, 26/12, twice), unrounded until it is compared, until the State gives its own method (#94) | `api/params/magi/income/pay_periods_per_year.yaml` |
| 2026-12-17 | Medically needy children, pregnant people and parents: use the regulation's limits, 138% of poverty for parents and 266% for children, and cite the State plan's single limit as the source that differs (#227) | #227 |
| 2026-12-17 | The same groups are not built until the State says which income method applies to them (#227). *Replaced on 2026-12-31* | #227 |
| 2026-12-23 | Community engagement: an answer in part is "not answered", unless what is on record settles every month (#364) | [community-engagement.md](architecture/community-engagement.md) |
| 2026-12-23 | Community engagement: an answer counts whenever it was given, before the notice too (#364) | [community-engagement.md](architecture/community-engagement.md) |
| 2026-12-31 | Medically needy children, pregnant people and parents are built now, before the State answers, as `llm-draft`. The limits stay shares of the poverty level: 138% for parents, 266% for children and 258% for pregnant people (#227) | [family-medically-needy.md](architecture/family-medically-needy.md) |
| 2026-12-31 | Their income is counted both by the SSI method (the State's regulation) and by the 1996 AFDC method (the State plan), and the smaller spend-down is used. No single State source says to do this; the State should confirm it (#227) | [family-medically-needy.md](architecture/family-medically-needy.md) |
| 2026-12-31 | They have no savings or property test, as the State's regulation says. The State plan's $4,000 and $6,000 is cited as the source that differs (#227) | [family-medically-needy.md](architecture/family-medically-needy.md) |

### Renewals and deadlines

| Date | Decision | Details |
|---|---|---|
| 2026-12-21 | Medicaid goes on until its renewal is decided, even when nobody has started it | [renewal.md](architecture/renewal.md), [case-view.md](architecture/case-view.md) |
| 2026-12-21 | Within the 90 days after coverage ends, what counts is the day the form or what it asked for came. With no day given, it is decided again if anything about the person was recorded in them | [renewal.md](architecture/renewal.md) |
| 2026-12-21 | SNAP, a required action done after the period ended: still a recertification, and its first month is no initial month (#45) | [snap-recertification.md](architecture/snap-recertification.md) |
| 2026-12-24 | A renewal is initiated by its first electronic check or its first decision, whichever comes first (#365) | [renewal.md](architecture/renewal.md) |
| 2026-12-24 | The State's time to decide runs from the day an application is complete. MAGI: when filed, whatever proof is owed. EAD and LTSS: when the last thing asked for came, and asking again moves the day (#366) | [complete-applications.md](architecture/complete-applications.md) |
| 2026-12-24 | A delay the law excuses extends a Medicaid limit by the days it lasted, no more. Staff who schedule hearings record a hearing's delays; the hearing officer only reads them (#367) | [delays.md](architecture/delays.md) |
| 2026-12-25 | Hearings (#47, in #387): notice of the day 15 days ahead for every program; a no-show counts only after adequate notice; the officer's own words are given in each language by a person | [appeals.md](architecture/appeals.md) |

### Applying, and who sees what

| Date | Decision | Details |
|---|---|---|
| 2026-12-21 | Workers are statewide, not limited to an office | [ADR 0010](adr/0010-record-scope.md), [ADR 0011](adr/0011-supervisor-dashboard.md) |
| 2026-12-21 | A sign-in is linked to a person by a one-time code a worker issues after checking who they are. A representative's holds only while the designation does | [account-links.md](architecture/account-links.md) |
| 2026-12-21 | An authorized representative is a designation, never a person on record or in a household. Copies of notices come first | [authorized-representatives.md](architecture/authorized-representatives.md) |
| 2026-12-21 | Saved applications: anyone who may enter applications may finish or discard one; kept until filed or discarded, then erased. Staff see all; an assister sees their own and those handed over by link | [application-drafts.md](architecture/application-drafts.md) |
| 2026-12-22 | Saved applications are shared within the organization that started them, with Social Security numbers masked for whoever may not reveal them | [application-drafts.md](architecture/application-drafts.md) |
| 2026-12-22 | Organizations are kept in the database by a new role, `account_admin`, that sees no case data. One organization a user, picked from those who have signed in; access ends at once | [organizations.md](architecture/organizations.md) |
| 2026-12-22 | Applying online: all four programs of the one application; a sign-in is linked only to someone new; signed with a typed name and an attestation; drafts are the applicant's alone | [apply-online.md](architecture/apply-online.md) |
| 2026-12-22 | Every sign-in needs a second factor, applicants' included | [authentication.md](architecture/authentication.md) |
| 2026-12-22 | Every supervisor sees every worker, statewide | [ADR 0011](adr/0011-supervisor-dashboard.md) |
| 2026-12-27 | One race and ethnicity record for every program, with the detailed categories, and "chose not to say" as an answer (#359) | [snap-application.md](architecture/snap-application.md) |
| 2026-12-28 | A merge ends every account link of both records, as themself or as a representative, claimed or still waiting, at once; undoing the merge doesn't bring one back | [account-links.md](architecture/account-links.md) |

### Reports and files

| Date | Decision | Details |
|---|---|---|
| 2026-12-23 | Counts of 1 to 10 are hidden in copies for anyone but the agency a report is for: CMS's rule, for every program, until a State rule is found | [ADR 0012](adr/0012-reporting-package.md) |
| 2026-12-23 | Only supervisors run reports | [ADR 0012](adr/0012-reporting-package.md) |
| 2026-12-23 | T-MSIS leaves out, and counts, pregnant people above 190% of poverty, long-term care by spend-down, and Medicare without a number on record | [tmsis.md](architecture/tmsis.md) |
| 2026-12-23 | T-MSIS codes: special income at home is group 39, a nursing facility is skilled care, and race or ethnicity nobody gave is "unspecified" from the first day | [tmsis.md](architecture/tmsis.md), `api/app/tmsis/coding.py`, `api/app/tmsis/participation.py` |
| 2026-12-24 | 834 files: age is counted on the first day of the month, and no reason is given for adds and deletes until the State's codes are known (#51) | `api/app/x12/enrollment.py`, `api/params/x12_834/` |

### The project

| Date | Decision | Details |
|---|---|---|
| 2026-12-23 | Only the merge agent merges, when the project owner says so, one pull request at a time and oldest first | [merging.md](merging.md) |
| 2026-12-26 | The goal is a full open-source replacement for RIBridges. Every part ships as a container and depends on open standards only. Who runs it, and where, stays open | [ADR 0004](adr/0004-containers-infrastructure-agnostic.md) |
| 2026-12-27 | Six design records are accepted as built: rules as cited, dated Python; the thin case; the look and feel; whose records a user may see; the supervisor dashboard; reports and metrics | [ADR 0006](adr/0006-rules-engine.md), [0008](adr/0008-case-continuity.md), [0009](adr/0009-ri-gov-look-and-feel.md), [0010](adr/0010-record-scope.md), [0011](adr/0011-supervisor-dashboard.md), [0012](adr/0012-reporting-package.md) |
| 2026-12-27 | The work queue: its index of what may be waiting is stored; only supervisors assign work; work is organized by household, across all its programs. A household here is the applicant and everything they file; when someone else in the home files, a supervisor decides | [ADR 0013](adr/0013-stored-work-queue.md) |
| 2026-12-28 | The browser tests use Playwright in TypeScript, in their own package | [ADR 0014](adr/0014-browser-tests.md) |
| 2026-12-28 | On GitHub, the browser tests and their videos run only when a person starts them. They are not required for a merge | [end-to-end-tests.md](architecture/end-to-end-tests.md) |

Earlier choices about the design are in the [ADRs](adr/README.md), each with its status.

## Settled by the standing rule

Settled by an AI under "favor the applicant". No person has confirmed these one by one; the owner can
change any of them. Older ones are in the lists under [open questions](#open-questions), each beside
its sources.

| Date | Question | Settled as | Details |
|---|---|---|---|
| 2026-12-27 | May a SNAP applicant answer "another race", for which FNS-101 has no line? | Yes, in their own words, on every form. Nobody picks a listed race for them. What stays open is how the report counts it | [snap-application.md](architecture/snap-application.md) |
| 2026-12-27 | What if an applicant doesn't give their race or ethnicity? | Nothing waits for it and the decision is the same. The question stays open; it is never filled in by observation | [snap-application.md](architecture/snap-application.md) |
| 2026-12-31 | Medically needy families, by the SSI method: do the children a pregnant person expects count in the group? The regulation doesn't say | Yes, as for MAGI | [family-medically-needy.md](architecture/family-medically-needy.md#interpretations-to-confirm) |
| 2026-12-31 | Up to what age is a medically needy child a child? The regulation's group is under 19, the State plan's under 18 | Under 19 | [family-medically-needy.md](architecture/family-medically-needy.md#interpretations-to-confirm) |

## Open questions

Only a person can close these. When one is decided, add it above and take it off here.

**For the project owner**
- **Who hosts the system** (#10).

**For FNS or the State**
- Medically needy children, pregnant people and parents (#227), built on the decisions of 2026-12-31: may
  the better of the SSI and AFDC methods be used? Are the regulation's limits or the State plan's used in
  practice, with 258% for pregnant people, and is there really no resource test?
- How does FNS-101 count an applicant whose only race is one the form has no line for? A State's
  extra categories have to map to the form's
  ([88 FR 86563](https://www.govinfo.gov/content/pkg/FR-2023-12-14/pdf/2023-27351.pdf)).
- By what other means are race and ethnicity collected when a SNAP applicant doesn't answer? 7 CFR
  272.6(g) requires one, and rules out observation.

**For reviewers:** the [SNAP review](review/README.md) (#137) and the Spanish wording, and the
readings listed in each document:
- SNAP: [questions C1 to C21](architecture/snap-review.md#questions-for-a-person-to-decide),
  [decisions](architecture/snap-determination.md#interpretations-to-confirm),
  [changes](architecture/snap-changes.md#interpretations-to-confirm),
  [notices](architecture/snap-notice.md#interpretations-to-confirm),
  [recertification](architecture/snap-recertification.md#interpretations-to-confirm),
  [answers](architecture/snap-answers.md)
- Medicaid: [MAGI rules](architecture/magi.md#interpretations-to-confirm),
  [MAGI applications](architecture/magi-application.md#interpretations-to-confirm),
  [community engagement](architecture/community-engagement.md#interpretations-to-confirm),
  [MSP](architecture/msp-application.md#interpretations-to-confirm),
  [Extra Help leads](architecture/lis-leads.md#interpretations-to-confirm),
  [renewal](architecture/renewal.md#interpretations-to-confirm),
  [medically needy families](architecture/family-medically-needy.md#interpretations-to-confirm),
  [notices](architecture/medicaid-notice.md#interpretations-to-confirm)
