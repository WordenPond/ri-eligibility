# Financial evidence: employment, income, expenses, resources

Issue #14. Code: `api/app/models/financial.py`, `api/app/services/financial.py`, migration `0006`.

## Principle: store what was reported, derive what counts

The tables hold **gross, as-reported facts**: an amount, a frequency, who receives or pays it,
and where it came from. They never hold a *countable* amount. Whether something counts, and
how much, differs by program:

| Example | MAGI (42 CFR 435.603) | SNAP (7 CFR 273.9) | SSI-related (20 CFR 416) |
|---|---|---|---|
| Child support received | Not income | Unearned income | Unearned income (1/3 of a child's excluded) |
| Alimony, pre-2019 divorce | Income | Unearned income | Unearned income |
| Self-employment | Net of business expenses | Gross minus costs of doing business | Net earnings from self-employment |
| Hourly wages | Converted to annual/monthly | Converted to monthly (×4.3333 weekly, ×2.1666 biweekly in Rhode Island; `snap.income_conversion`) | Monthly as received |

Those conversions and exclusions are rules (Phase 2, ADR 0006), each with a citation and an
effective date. Putting them in columns would hard-code one program's view into shared data.

## Tables

All are bitemporal evidence tables (see [bitemporal-evidence.md](bitemporal-evidence.md)).

| Table | One row is | Notes |
|---|---|---|
| `employment` | A job or self-employment | Earnings are separate `income` rows |
| `income` | One stream of gross income at a frequency | `amount` is per period; per hour when `frequency = hourly`, with `hours_per_week`; `for_person_id` exactly for `foster_care`: whom a foster care or guardianship payment is for |
| `expense` | An expense paid by a person | `for_person_id` for dependent care and medical; `address_id` for shelter and utilities |
| `resource` | Anchor for an asset (not evidence) | Lets joint owners share one asset |
| `resource_valuation` | What the asset is and is worth | One per resource at a time; account numbers encrypted |
| `resource_ownership` | A person's share of an asset | Shares sum to at most 1; `can_access` for jointly held accounts |

`income.employment_lineage_id` points at the employment *lineage*, so a pay change or a
correction to the job doesn't break the link.

### Program-specific detail

Each table except `resource_ownership` has `attributes` (JSONB) with `attributes_type` and
`attributes_version`. When detail is needed (divorce year for alimony, a burial fund's
designation), register a fact type ([fact-types.md](fact-types.md)) and pass
`attributes=("code", {...})`. The service validates it, and the database requires the type to
exist and untyped attributes to be empty.

## Validation

The database enforces single-row rules: non-negative amounts, hours only for hourly income,
business expenses only for self-employment, typed attributes, one valuation per resource and
one ownership row per owner at a time.

`FinancialEvidence` adds cross-row rules: income links only to the earner's own job of the
matching kind, ownership shares never exceed 100%, and only financial accounts carry account
numbers. Inputs are checked before anything is written, and error messages never include
amounts or account numbers.

## Sensitive data

- **Account numbers** are encrypted with the field cipher, bound to the resource
  (`resource_valuation|<resource_id>|account_number`), with the last four digits kept for
  display. `reveal_account_number` is the only decryption path; #19 will audit it.
- **FTI.** Facts sourced from IRS data (`EvidenceSource.FDSH_IRS`) are federal tax information.
  `is_fti(row)` identifies them; isolation and access control come in #20.
- **Logs** carry ids only, never types, amounts, payers or account digits. Of an income from the
  IRS, even the type is FTI. Tests check this (#139).
