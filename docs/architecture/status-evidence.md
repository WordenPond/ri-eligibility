# Status evidence: immigration, disability, Medicare, other coverage, stays

Issue #15. Code: `api/app/models/status.py`, `api/app/services/status.py`, migration `0007`.

## Principle: facts, not eligibility flags

Like [financial evidence](financial-evidence.md), these tables hold what was reported or
verified. They do **not** hold conclusions such as "qualified non-citizen", "five-year bar met"
or "disabled for SNAP purposes".

The reason is concrete. P.L. 119-21 §71109 (Medicaid, 10/1/2026) and §10108 (SNAP) changed which
non-citizens are eligible without changing a single fact about anyone. A refugee who adjusted to
LPR status in 2024 is the same person before and after; only the rule changed. With the facts
stored (status, prior status, dates, military connection, quarters, sponsor), the rules engine
can evaluate both versions of the law for any date, and redeterminations explain themselves.

## Tables

All are bitemporal evidence tables with typed `attributes` (see
[fact-types.md](fact-types.md)).

| Table | One row is | At a time |
|---|---|---|
| `immigration_status` | A person's citizenship or immigration status | One per person |
| `disability` | A disability or blindness finding, and who made it (SSA, state review team, VA, RRB, physician, self-report) | Many (SSA and VA findings can coexist) |
| `medicare_entitlement` | Entitlement to one Medicare part, A to D; dates are the valid period | One per person and part |
| `other_coverage` | Health coverage other than Medicaid/Medicare (third-party liability, MEC checks) | Many |
| `institutional_stay` | A stay in a facility, admission to discharge | One per person (a transfer ends one stay and starts the next) |

### Notes

- **Immigration.** `prior_status` is only for LPRs who adjusted from another status. Several
  five-year-bar exemptions depend on it. Citizens and nationals cannot carry a prior status,
  sponsor or SAVE case, and document types must match citizen versus non-citizen status.
- **Medicare.** The MBI is a person identifier (`person_identifier`, type `mbi`), so it isn't
  stored here. `premium_free` applies to Part A only, `plan_id` to C and D, and state buy-in to
  A and B.
- **Disability.** A VA rating is only valid from the VA, in steps of 10. A self-reported
  disability has no determination date.
- **Stays versus residence.** `residence.living_arrangement` says where someone lives. A stay
  records the episode that LTSS (the 30-day continuous stay), inmate-exclusion and SNAP
  institution rules look at. Correctional stays record whether the person is held pending
  disposition of charges.

## Sensitive data

- Immigration document numbers and insurance policy numbers are encrypted with the field
  cipher. The ciphertext is bound to the fact's **lineage**, so it survives corrections and
  changes. Policies also keep a last-4 for display.
- `reveal_document_number` and `reveal_policy_number` are the only decryption paths; #19 will
  audit them.
- Logs carry ids and categories (status, facility type) only, never document numbers, SAVE
  case numbers or facility names. A test checks this.
