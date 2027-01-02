# A person's Medicaid record in NIEM (#49)

[NIEM 6.0](https://github.com/niemopen/niem-model) is a vocabulary public agencies share
for exchanging information, with a domain for human services. Like [FHIR](fhir.md), it is a mapping layer here, never
the model itself (ADR 0005): the record is read, said in NIEM's terms, and nothing about it is
stored.

```
python -m app.interop niem PERSON YYYY-MM-DD FILE     # their record on that day
```

`api/app/interop/record.py` gathers the record and says what may be in one, for both formats. In
`api/app/interop/niem/`, `message.py` turns it into a message and reads no database, `schema.py`
checks the result, and `writer.py` joins them.

**Test messages only.** What is refused and what is never in a record is the same as
[in FHIR](fhir.md#what-is-never-in-one): no production, no real Social Security number, nobody
without Medicaid or a Medicare Savings Program that day, no SNAP, no federal tax information. Each
message says `rie:TestDataIndicator`. Nothing is sent anywhere, and there is no client.

## The message

A NIEM message is JSON-LD with one message object, `rie:MedicaidRecord`. Names are NIEM's own
wherever its model has one that means the same: `nc` is its core and `hs` its human services
domain. What it has no name for is ours, `rie`, and is defined in `message.xsd`, as NIEM's rules
ask of an extension. Objects with the same `@id` are the same object, so a person is described once
and named by id elsewhere.

| On record | NIEM 6.0 | Notes |
|---|---|---|
| Person, name, sex, birth date, death | `nc:PersonType` | As `rie:RecordSubjectPerson`. The legal name has category code `Legal`; the preferred name says so in words, since NIEM has no code for it |
| Race and ethnicity | `nc:PersonRaceText`, `nc:PersonEthnicityText` | Only an answer Medicaid asked for, each in words. Choosing not to say is no race, so it is left out. Where it came from is the person's own `nc:Metadata` |
| MSIS number, Medicare number | `nc:PersonOtherIdentification` | With what kind it is and who gave it. `nc:PersonStateIdentification` is a state ID card, which this isn't |
| Home, temporary residence | `nc:PersonResidenceAssociation` | With its own dates |
| Mailing address, telephone | `nc:PersonContactInformation` | A mailing address is a way to reach someone, not where they live |
| Parent or child | `hs:ParentChildAssociation` | And NIEM's own for step, adoptive and foster parents |
| Spouse, domestic partner | `nc:PersonUnionAssociation` | A spouse has no category code: marriage or civil union isn't on record |
| Any other relative, a guardian | `rie:RelatedPersonAssociation` | NIEM's `nc:PersonAssociation` can't say who is whose grandparent, and its `hs:GuardianWardAssociation` is for a minor only |
| People on the application the coverage came from | `nc:PersonAssociation` | Not a household: those are derived, never stored, and NIEM has none either. Someone who isn't also a relative is named by id alone |
| Medicaid or MSP segment | `hs:SocialServiceProgram` | `hs:ProgramEligibleStartDate` and `EndDate`; the eligibility group is `rie:EligibilityGroupText`. Coverage that goes on until its renewal is decided (42 CFR 435.930(b)) has no end date |
| Managed care, Medicare, other coverage | `hs:HealthInsurance` | The plan's number is `rie:HealthPlanID`. A policy number is never sent |
| Authorized representative (Medicaid) | `rie:AuthorizedRepresentativeAssociation` | What they may do (42 CFR 435.923(b)), on what basis and since when. NIEM has nothing for consent |
| Source and verification of each record | `nc:Metadata` | On the object each record became. For coverage, the determination's id; never what it read |

Every date range includes its last day and ours end on the day after it, so every end is a day
earlier. That is so for `hs:ProgramEligibleEndDate` too, which NIEM defines as the day someone
"lost eligibility": here it is the last day covered.

**Not in a message:** the audit log, which NIEM has no place for (it is in FHIR).

## How it is checked

`message.schema.json` is the message's format, in JSON Schema. `make niem-schema` writes it from
NIEM's published model (release `6.0-ps02`, checksums checked) and `message.xsd`: it stops when the
message names a property NIEM doesn't have, or doesn't have in that type, and takes each code list
from the model. Each message is checked against it before it is written, and one that fails is
refused with the path of what is wrong, never its value. NIEM's CSV files are what is read; its
XML schemas are the normative ones, so messages are checked against those too:

```
git clone --depth 1 --branch 6.0-ps02 https://github.com/niemopen/niem-model
python3 scripts/niem_xml.py niem-model MESSAGE...
```

That writes each message as its equivalent in XML and has `xmllint` check it. On 2026-12-29 all six example
messages of `api/tests/test_niem.py` were valid, by it and by an independent JSON Schema library
and JSON-LD processor, and NIEM's own rule checker for extension schemas found nothing in
`message.xsd`.

## Sources

- NIEM 6.0 Project Specification 02, [niem-model](https://github.com/niemopen/niem-model/tree/6.0-ps02)
  (Copyright (c) OASIS Open 2025, CC BY 4.0)
- [NIEM Naming and Design Rules 6.0](https://github.com/niemopen/niem-naming-design-rules),
  sections 4.16 (augmentations), 13 (JSON messages) and 14.2 (what a message means)
- 42 CFR 431.300 to 431.302, 435.923, 435.930(b); 7 CFR 272.1(c)
