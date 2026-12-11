# Fact-type registry

Typed, versioned, classified JSONB for facts that don't merit their own table (ADR 0005: "JSONB validated by a registry, never EAV"). Code: `api/app/facts/`, `api/app/services/facts.py`, `api/app/models/facts.py`. Migration `0005`.

## Defining a fact type

```python
@REGISTRY.fact_type("pregnancy", 1, "… cite the rule that uses it (42 CFR 435.603(b)) …")
class PregnancyV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_due_date: date = classified(DataClass.PHI)
    number_expected: int = classified(DataClass.PHI, default=1, ge=1, le=8)
```

Registration fails at import time unless all of the following hold:
- the code is snake_case;
- versions run 1, 2, 3 … with no gaps or redefinitions;
- the model sets `extra="forbid"`;
- **every field has a data class**.

## Data classes

`public < pii < phi < ssa < fti < 42cfr2`. A field's class is stored in its JSON Schema (`x-data-class`), and a fact type's class is its most restrictive field. Encryption, row-level security (#20), audit (#19) and export rules key off these classes.

## Versions are immutable

- `python -m app.facts sync` copies every registered version into the `fact_type` table. It runs after `alembic upgrade head` in `make migrate`, the dev container, and the local deploy.
- `fact_type` rows can't be updated or deleted (trigger). Syncing a version whose schema changed in code fails with `RegistryDriftError`. To change a schema, register the next version.
- `person_fact` rows reference `(fact_type_code, fact_type_version)` by foreign key, so an unregistered type can't be stored.
- Rows are always parsed with the version they were written under. Corrections validate against the latest version and upgrade the row.

## Validation errors

`FactValidationError` messages give only the field path and the rule that failed. **They never include the submitted value**, because it may be PII.

## When to use a typed table instead

Promote a fact type to its own table if any of these apply:
- it's queried heavily;
- it's used across programs;
- it holds money, dates or person references that need real constraints.

Examples are income, resources and immigration status (#14, #15). Typed tables can still carry an `attributes` JSONB column validated through the same registry.
