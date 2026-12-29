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
- **If the same value means something else in a new version,** register what turns the old attributes into the new ones with `@REGISTRY.upgrade(code, version)`. Read rows with `current_attributes(row)`, which applies it. The stored row stays as it is.

## Validation errors

`FactValidationError` messages give only the field path and the rule that failed. **They never include the submitted value**, because it may be PII.

## Facts SNAP needs (#113)

What the application form does not ask and no table holds. [snap-determination.md](snap-determination.md)
says which open fact each one answers.

| Code | Holds | About |
|---|---|---|
| `student_status` (version 2) | Enrollment, level, work-study, training, child care | Each person |
| `immigration_history` | A permanent resident's earlier statuses and the conditions for SNAP | Each person |
| `ssn_status` | Why there is no Social Security number on record. Never a number | Each person |
| `immigration_status_declined` | That the household chose not to give the person's citizenship or immigration status (#126). Never a status | Each person |
| `disability_benefit` | A benefit or finding that makes someone disabled for SNAP | Each person |
| `snap_living_situation` (version 2) | Boarder, roomer, foster child and so on, whether the household wants to include them, and the kind of place | Each person |
| `snap_disqualification` | The result of checking the disqualification records | Each person |
| `snap_work_status` | Answers for work registration and the time limit | Each person |
| `ri_works_coverage` | Whether the family's RI Works grant covers the person | Each person |
| `identity` | That someone is who they say they are. Not how it was shown | The applicant, for SNAP |
| `snap_interview` | One interview of a SNAP application, held or missed: its day and how. Version 2 adds `contacted`, the household getting in touch after missing one, with no `method` (#45). Never what was said in it | The applicant |
| `energy_assistance` | Whether the household received energy assistance | The applicant |
| `heating_or_cooling` | Whether it is billed for heat or air conditioning, when no bill shows that | The applicant |
| `snap_household` | Answers about the household as a whole | The applicant |
| `nac_vulnerable_individual` | Whether someone would be endangered if the National Accuracy Clearinghouse shared their information, and whether they said so or the State found it. Never why ([nac.md](nac.md), #37) | Each SNAP participant |
| `nac_query` | A query of the National Accuracy Clearinghouse at application or when someone joined, and its matches, each with how it was resolved. The other State's code is kept for the record and never shown ([nac.md](nac.md), #37) | Each person queried |

- **Unanswered is not "no".** A field nobody has answered is left out or null. An empty list, or
  `none`, means the person was asked and it doesn't apply.
- **Sensitive details are never asked for.** `exempt_facility` and `other_exemption` cover treatment
  programs and shelters without saying which.

## Facts the Medicare Savings Programs, EAD and LTSS need (#231)

| Code | Holds | About |
|---|---|---|
| `asset_transfer` | An asset given away or sold: its equity value, what was received, what was given back, and the exemption found, if any. Valid from the day of the transfer | Whoever made it, the applicant or the spouse |
| `level_of_care` | The level of care the State's assessment found, who assessed it, and when | The LTSS applicant |
| `ltss_answers` | Whether the person applies, the setting of care sought, the first month before the application asked for, and that they have no Medicare. Version 2 adds what the patient share needs: where someone at home lives, SSI 1619(b) status, dependent family, an ordered spousal allowance, special needs, and a home kept for a return. Version 3, for an application filed with other programs', adds its own monthly costs, and marks medical expenses and assets given away that nobody has said yet | Each person on an LTSS application |
| `ead_answers` | Whether the person applies | Each person on an EAD application |
| `msp_answers` | Whether the person applies, that they have no Part A, may buy it after work, have Part B for immunosuppressive drugs only, and when the applicant applied for Extra Help and whether they objected. Version 2: whether an Extra Help lead reported no income or resources (`figures_not_reported`, #215) | Each person on an MSP application |

## Facts the T-MSIS Eligible file reports (#50)

Recorded by a worker at `/v1/people/{id}/facts/{code}` or, for the first three, on the one
application. Each is reported in its own segment ([tmsis.md](tmsis.md#what-a-worker-records)).

| Code | What | About |
|---|---|---|
| `phone` | A telephone number and its kind | Each person |
| `race_ethnicity` | Ethnicity and race in the categories of the HHS standards under ACA section 4302, and whether the person is an Indian as 42 CFR 447.50 defines it. Voluntary; a new answer replaces the one before it. Version 2 adds `declined`: asked, and chose not to say. No rule reads it | Each person; on SNAP's own form, the applicant |
| `functional_disability` | The standards' six disability questions, each yes, no or not answered. Voluntary; a new answer replaces the one before it | Each person |
| `managed_care_enrollment` | A managed care plan's number and kind (42 CFR 438.2) | Each enrollee |
| `rhp_category` | Which Rhody Health Partners rate cell an adult with a disability is in: intellectual disability, severe and persistent mental illness, or another disability ([x12-834.md](x12-834.md#pay-levels-and-capitation)). A new answer replaces the one before it | Each RHP member |
| `health_home` | A health home: its State plan amendment, its name, its provider number, and the chronic conditions that qualify the person (SSA 1945) | Each enrollee |
| `pharmacy_lock_in` | The provider someone is locked in to, its CMS provider type, and the services (42 CFR 431.54(e)) | Each person locked in |
| `money_follows_the_person` | A Money Follows the Person transition: where from, where to, with family or not, and, once it ends, why (DRA 2005 section 6071) | Each participant |
| `demonstration_1115a` | A CMS Innovation Center model the person is in (SSA 1115A) | Each participant |
| `hcbs_condition` | The target groups of home and community-based services outside a health home (SSA 1915(c), (i), (j), (k)) | Each participant |

## Facts every program reads

| Code | Holds | About |
|---|---|---|
| `death` | That the person died, valid from the day of death and never ending, and who reported it. Retracted, never written over, when reported in error ([death.md](death.md), #52) | Each person |
| `deadline_delay` | Why the agency could not decide a Medicaid application or a hearing in time, for a reason the law excuses, and from when until when ([delays.md](delays.md), #367) | The person it concerns, or the applicant with `everyone` |
| `information_request` | Something asked for to decide an EAD or LTSS application, and the day it came ([complete-applications.md](complete-applications.md), #366) | The person it concerns, or the applicant with `everyone` |
| `signed_form` | Who signed an application or a Medicaid renewal form that a worker took in, how and when ([signed-forms.md](signed-forms.md), #42) | Whoever applied, or the person renewed |
| `renewal_check` | That a data source was asked in order to renew the person's Medicaid: the application, the month that renews their period, what was asked about and the day. Never what was found ([renewal.md](renewal.md#when-a-renewal-is-initiated), #365) | Each person whose period the month renews |

## When to use a typed table instead

Promote a fact type to its own table if any of these apply:
- it's queried heavily;
- it's used across programs;
- it holds money, dates or person references that need real constraints.

Examples are income, resources and immigration status (#14, #15). Typed tables can still carry an `attributes` JSONB column validated through the same registry.
