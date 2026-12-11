# Household graph

The shared facts that program units are **derived** from (ADR 0005). Nothing stored here is a program household: a MAGI household (42 CFR 435.603(f)), a SNAP household (7 CFR 273.1) and an LTSS spousal pair are all computed by rules from this graph for a given person, month and known-at time.

Code: `api/app/models/household.py`, `api/app/services/household.py` (`HouseholdGraph`). Migration `0004`. Every fact table is bitemporal evidence (see [bitemporal-evidence.md](bitemporal-evidence.md)).

| Fact | Table | Database-enforced rules |
|---|---|---|
| Relationship | `relationship` | Stored once per pair, `from_person_id < to_person_id`, with the inverse derived on read. One family and one legal/caretaker relationship per pair at a time. |
| Address | `address` | Shared and immutable; de-duplicated on a normalized key (USPS-style abbreviations); state, ZIP and FIPS formats checked |
| Residence | `residence` | One home, one mailing and one temporary residence per person at a time. Only a homeless home residence may omit the address. |
| Lives with | `living_group(_member)` | One living group per person at a time |
| Purchases and prepares meals with (7 CFR 273.1(a)) | `meal_group(_member)` | One meal group per person at a time |
| Parental control of a non-parent (7 CFR 273.1(b)(1)(iii)) | `parental_control` | Not self; one fact per pair at a time |
| Tax filing intent | `tax_filing_intent` | One per person per tax year. A status is required exactly when filing, and a joint filer exactly when filing jointly. |
| Dependent claim | `tax_dependent_claim` | Not self. One claimant per dependent per tax year: the tie-breaker rules in 26 USC 152(c)(4) and 152(d)(3) each designate one. |

## Reading relationships

`relate(a, b, PARENT)` means "a is the parent of b". `relationships_of(b, on)` returns `RelatedPerson(a, PARENT)`: the related person and their role relative to the viewer. Recording the same pair again from the other side, for example `relate(b, a, CHILD)`, is a conflict rather than a second row. Contradictory inverses therefore can't exist.

Family and legal relationships are separate categories, so a grandmother can also be a legal guardian at the same time. Caretaker relative follows 42 CFR 435.4.

## Co-residence

`co_residents(p, on)` combines two sources:
- the members of `p`'s living group;
- people whose **home** residence is the same address.

Mailing addresses never imply living together. A homeless residence has no address, so it implies no co-residence; record a living group instead. Meal groups are separate from living groups, because roommates can live together but buy and cook separately.

## Conflicts

Real-world conflicts raise `GraphConflictError` with a plain explanation. Examples are a child claimed by two taxpayers, two overlapping home residences, or being in two living groups. The caller rolls back and resolves the facts, usually as a caseworker task. Invalid input, such as relating a person to themselves, raises `GraphError` before anything reaches the database.
