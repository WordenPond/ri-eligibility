# A person's Medicaid record in FHIR (#49)

HL7 FHIR R4 (4.0.1) is what health plans, health information exchanges and CMS's interoperability
rules read. It is a mapping layer here, never the model itself (ADR 0005): the record is read,
said in FHIR's terms, and nothing about it is stored.

```
python -m app.interop fhir PERSON YYYY-MM-DD FILE     # their record on that day
python -m app.interop fhir-access PERSON FILE         # who used it, and why
```

`api/app/interop/record.py` gathers one person's records and says what may be in one, for this and
for [NIEM](niem.md). In `api/app/interop/fhir/`, `resources.py` turns each record into a resource
and reads no database, `bundle.py` puts them together, and `definitions.py` checks the result.

**Test bundles only.** The command refuses to run in production, and refuses anyone with a Social
Security number that isn't synthetic. Each bundle carries HL7's own mark for test data (`HTEST`).
Nothing is sent anywhere: there is no endpoint and no client. Who might read this over an API, and
under which agreement, is for a person to decide.

## What each record becomes

| On record | FHIR R4 | Notes |
|---|---|---|
| Person, name, birth date, death | `Patient` | Legal name `official`, preferred name `usual`; aliases and maiden names aren't sent. `gender` is the sex on the record, which is what the agency keeps for administration |
| MSIS number | `Patient.identifier`, type `MA` | No `system`: the State publishes no address for its numbers. The person's id in this system is the second identifier |
| Race and ethnicity | `Patient.extension`, US Core's two | Only an answer Medicaid asked for. The category, CDC's detailed code where it has one, and all of it in words; someone who chose not to say is `ASKU`. Whether someone is an Indian under 42 CFR 447.50 isn't sent: it is no race |
| Residence, telephone | `Patient.address`, `Patient.telecom` | Home `home`, temporary `temp`, mailing `postal`, each with its dates |
| Relationship | `RelatedPerson` | Who they are to the patient (v3-RoleCode), their name and the dates; nothing else about them |
| People on the application the coverage came from | `Group` | Not a household: those are derived for each person and program, never stored. The others are named by id alone |
| Medicaid or MSP segment | `Coverage`, `SUBSIDIZ` | `class` `group`: the eligibility group. Coverage that goes on until its renewal is decided (42 CFR 435.930(b)) has no last day |
| Managed care enrollment | `Coverage`, `SUBSIDMC` | With its own dates; `class` `plan` |
| Medicare part | `Coverage`, `PUBLICPOL` | The Medicare number as its identifier; `class` `plan` for Parts C and D |
| Other health coverage | `Coverage` | The policy number is never sent |
| Authorized representative (Medicaid) | `RelatedPerson` and `Consent` | What they may do (42 CFR 435.923(b)) in `provision.action` |
| Source and verification of each record | `Provenance` | One for each record, about the resource it is in. FHIR names whole resources, so `activity` says which record it was |
| The decision behind coverage | `Provenance` | The determination's id; never what it read |
| Audit event | `AuditEvent` | Who, what, when, why, and which kinds of data. Others the same event touched aren't named |

A FHIR period includes its last day and ours ends on the day after it, so every end is a day
earlier. Where no code says what the record says, the resource says it in words (`text`) without a
code, or with a wider code that is certainly true: an aunt or uncle is `EXT`, extended family.

## What is never in one

- **Anyone without Medicaid or a Medicare Savings Program that day.** Medicaid information is
  disclosed only to administer the program (42 CFR 431.300 to 431.302).
- **SNAP** (7 CFR 272.1(c)): neither its coverage and representatives, nor a relative who isn't on
  the Medicaid application.
- **Social Security numbers.** US Core: they "SHOULD NOT be used as a patient identifier in
  Patient.identifier.value".
- **Federal tax information,** and coverage decided on it.
- **Income, resources, disability and immigration status.** FHIR has no resource for means-tested
  facts, and administering coverage doesn't need them.
- **Race and ethnicity that only SNAP asked for,** or recorded before who asked was kept. 7 CFR
  272.1(c)(1) lets SNAP's information go to those who administer some other programs, but who
  would read these files isn't decided, so none is sent.
- **Language.** The one on record is a placeholder unless someone was asked.

What is left out of a bundle that could have been expected in it is counted by a reason in
`REASONS`, and the command prints each count in words, never whom it is about.

## How it is checked

`definitions.json` is read from HL7's own package by `make fhir-definitions` (its checksum is
checked): each element of the resources written, how often it may occur, its type and format, the
codes of required bindings, every code of the systems used, and the codes US Core's extensions
take. Each bundle is checked against it
before it is written, along with the rules FHIR states only in words, and one that fails is
refused with the path of what is wrong, never its value.

That check is ours, so it was compared with HL7's own validator (7.0.11) on 2026-12-28: 0 errors.
Its warnings are of three kinds: no human-readable narrative in a resource, which FHIR recommends;
elements said in words because no code fits; and the identifier types `MA` and `MC`, which are
HL7's own but not in the short list FHIR suggests. To run it again, save a bundle and run
[`validator_cli.jar`](https://github.com/hapifhir/org.hl7.fhir.core/releases) on it with
`-version 4.0.1 -tx n/a`, which sends nothing to a terminology server.

The race and ethnicity extensions were checked the same way on 2026-12-29 with US Core's package added
(`-ig hl7.fhir.us.core#6.1.0`): 0 errors. Without a terminology server it can't look up CDC's codes, so
those are held to HL7's list by our own check only.

A bundle isn't claimed to conform to US Core or to any other implementation guide.

## Sources

- [FHIR R4](https://hl7.org/fhir/R4/), package `hl7.fhir.r4.core` 4.0.1 (CC0-1.0), and its
  [identifier registry](https://hl7.org/fhir/R4/identifier-registry.html)
- [US Core 6.1.0, Patient](https://hl7.org/fhir/us/core/STU6.1/StructureDefinition-us-core-patient.html)
- [US Core 6.1.0, race](https://hl7.org/fhir/us/core/STU6.1/StructureDefinition-us-core-race.html)
  and [ethnicity](https://hl7.org/fhir/us/core/STU6.1/StructureDefinition-us-core-ethnicity.html).
  The codes are CDC's, read from HL7's copy (`v3-Race`, `v3-Ethnicity`); their categories are those
  of NLM's value sets 2.16.840.1.114222.4.11.836 and .837
- 42 CFR 431.300 to 431.302, 435.923, 435.930(b); 7 CFR 272.1(c)
