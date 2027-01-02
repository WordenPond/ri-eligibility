"""Writes the JSON Schema of our NIEM message from NIEM's own published model (#49).

    make niem-schema

Reads the NIEM 6.0 model (the release's CSV files, checksums checked) and our message model
(api/app/interop/niem/message.xsd), and writes api/app/interop/niem/message.schema.json: for each
type the message uses, the properties it keeps, how often each occurs, and the values its texts,
dates and codes may have. A property the model doesn't have, or doesn't allow in that type, stops
it, so the message can't name something NIEM doesn't. Run it only when the message changes, then
read the diff.

Only NIEM's public files are read (CC BY 4.0, OASIS Open); nothing about anyone is sent.
"""

import csv
import hashlib
import io
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

RELEASE = "https://raw.githubusercontent.com/niemopen/niem-model/6.0-ps02/csv/"
SHA256 = {
    "Property": "e18b6739c9bf1729437ba80bf270a0a65fed61b72d98f76806a0fae549fd1043",
    "Type": "d63f31c94d912b4d8d08236772af46fed3fc09c113972e89b75bfd970b60afd8",
    "TypeContainsProperty": "65421ee9ed61753bd4dec5440d550276f591623107440da555aa534648d0d047",
    "Facet": "90f6f53c9ffc5a6336250d1955b8e0d57fb1e200003003e14a87e763556b36e4",
    "Namespace": "0a718d1231b140c97ebbcfcb242060ffd991ee9bf1c6a7b56bfbaf95528d99b3",
}
MODEL = Path("api/app/interop/niem/message.xsd")
MESSAGE = "rie:MedicaidRecord"
# What the message keeps of each NIEM type: a value there may be once, "1" is there always, "*" any
# number of times, "+" at least once. The types of message.xsd keep all of theirs, plus what is
# here. "@id" is JSON-LD's: objects with the same one are the same object (NDR 6.0, rule 13-6).
ASSOCIATION = {"nc:AssociationDateRange": "?", "nc:AssociationDescriptionText": "?"}
PARENT_CHILD = {**ASSOCIATION, "hs:Child": "1", "hs:Parent": "1", "nc:Metadata": "*"}
KEPT: dict[str, dict[str, str]] = {
    "nc:PersonType": {
        "@id": "1",
        "nc:PersonBirthDate": "?",
        "nc:PersonContactInformation": "*",
        "nc:PersonDeathDate": "?",
        "nc:PersonEthnicityText": "*",
        "nc:PersonName": "*",
        "nc:PersonOtherIdentification": "*",
        "nc:PersonRaceText": "*",
        "nc:PersonSexText": "?",
        "hs:HealthInsurance": "*",
        "nc:Metadata": "*",
    },
    "hs:ChildType": {"@id": "1"},
    "nc:PersonNameType": {
        "nc:PersonGivenName": "?",
        "nc:PersonMiddleName": "?",
        "nc:PersonSurName": "?",
        "nc:PersonNameSuffixText": "?",
        "nc:PersonNameCategoryCode": "?",
        "nc:PersonNameCategoryText": "?",
        "nc:Metadata": "*",
    },
    "nc:DateType": {"nc:Date": "?", "nc:DateTime": "?", "nc:Metadata": "*"},
    "nc:DateRangeType": {"nc:StartDate": "?", "nc:EndDate": "?"},
    "nc:IdentificationType": {
        "nc:IdentificationID": "1",
        "nc:IdentificationCategoryText": "1",
        "nc:IdentificationIssuerText": "1",
    },
    "nc:ContactInformationType": {
        "nc:ContactMailingAddress": "?",
        "nc:ContactTelephoneNumber": "?",
        "nc:Metadata": "*",
    },
    "nc:TelephoneNumberType": {
        "nc:FullTelephoneNumber": "1",
        "nc:TelephoneNumberCategoryText": "?",
    },
    "nc:FullTelephoneNumberType": {"nc:TelephoneNumberFullID": "1"},
    "nc:AddressType": {
        "nc:AddressDeliveryPointText": "1",
        "nc:AddressCityName": "1",
        "nc:AddressState": "1",
        "nc:AddressCountry": "1",
        "nc:AddressPostalCode": "1",
        "nc:AddressPostalExtensionCode": "?",
    },
    "nc:StateType": {"usps:StateCode": "1"},
    "nc:CountryType": {"iso_3166:CountryAlpha2Code": "1"},
    "nc:LocationType": {"nc:Address": "1"},
    "nc:PersonResidenceAssociationType": {
        **ASSOCIATION,
        "nc:Person": "1",
        "nc:Location": "1",
        "nc:Metadata": "*",
    },
    "nc:PersonAssociationType": {**ASSOCIATION, "@id": "?", "nc:Person": "+"},
    "nc:PersonUnionAssociationType": {
        **ASSOCIATION,
        "nc:Person": "+",
        "nc:PersonUnionCategoryCode": "?",
        "nc:Metadata": "*",
    },
    "hs:ParentChildAssociationType": PARENT_CHILD,
    "hs:AdoptiveParentChildAssociationType": PARENT_CHILD,
    "rie:RelatedPersonAssociationType": {**ASSOCIATION, "nc:Metadata": "*"},
    "rie:AuthorizedRepresentativeAssociationType": {**ASSOCIATION, "nc:Metadata": "*"},
    "nc:ProgramType": {
        "@id": "1",
        "nc:ActivityName": "1",
        "nc:ProgramPerson": "1",
        "nc:ProgramAdministrator": "1",
        "hs:ProgramEligibleStartDate": "1",
        "hs:ProgramEligibleEndDate": "?",
        "rie:EligibilityGroupText": "?",
        "nc:Metadata": "*",
    },
    "nc:EntityType": {"nc:EntityOrganization": "1"},
    "nc:OrganizationType": {"nc:OrganizationName": "1"},
    "hs:HealthInsuranceType": {
        "nc:InsuranceCarrierName": "1",
        "nc:InsuranceCoverageCategoryText": "1",
        "nc:InsuranceEffectiveDateRange": "1",
        "rie:HealthPlanID": "?",
        "nc:Metadata": "*",
    },
    "nc:MetadataType": {
        "nc:DescriptionText": "1",
        "nc:LastUpdatedDate": "1",
        "nc:ReportedDate": "?",
        "nc:SourceIDText": "1",
        "nc:SourceText": "1",
        "rie:VerificationStatusText": "?",
    },
}
ID = {
    "type": "string",
    "pattern": "^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
}
# The JSON of each XML Schema type the message's values have.
VALUES: dict[str, dict[str, Any]] = {
    "xs:string": {"type": "string", "pattern": "\\S"},
    "xs:token": {"type": "string", "pattern": "\\S"},
    "xs:boolean": {"type": "boolean"},
    "xs:date": {"type": "string", "format": "date"},
    "xs:dateTime": {"type": "string", "format": "date-time"},
}
XS = "{http://www.w3.org/2001/XMLSchema}"


class Model:
    """NIEM's model and ours, by qualified name (``nc:PersonType``)."""

    def __init__(self, files: dict[str, list[dict[str, str]]]) -> None:
        self.namespaces = {n["NamespacePrefix"]: n["VersionURI"] for n in files["Namespace"]}
        self.type_of = {p["QualifiedProperty"]: p["QualifiedType"] for p in files["Property"]}
        self.abstract = {
            p["QualifiedProperty"] for p in files["Property"] if p["IsAbstract"] == "1"
        }
        self.instead: dict[str, list[str]] = defaultdict(list)
        for p in files["Property"]:
            self.instead[p["SubstitutionGroupQualifiedProperty"]].append(p["QualifiedProperty"])
        self.parent = {t["QualifiedType"]: t["ParentQualifiedType"] for t in files["Type"]}
        self.simple = {t["QualifiedType"]: t["SimpleQualifiedType"] for t in files["Type"]}
        self.holds: dict[str, list[str]] = defaultdict(list)
        self.needs: set[str] = set()  # types that require something: of a value, an attribute
        for held in files["TypeContainsProperty"]:
            self.holds[held["QualifiedType"]].append(held["QualifiedProperty"])
            if held["MinOccurs"] != "0":
                self.needs.add(held["QualifiedType"])
        self.codes: dict[str, list[str]] = defaultdict(list)
        for facet in files["Facet"]:
            if facet["FacetName"] == "enumeration":
                self.codes[facet["QualifiedType"]].append(facet["FacetValue"])
        self.says: dict[str, str] = {}
        self.ours: dict[str, dict[str, str]] = {}

    def add(self, schema: ET.Element) -> None:
        """The types and properties of our own message model."""
        for element in schema.findall(f"{XS}element"):
            name = f"rie:{element.attrib['name']}"
            self.type_of[name] = element.attrib["type"]
            self.instead[element.get("substitutionGroup", "")].append(name)
            self.says[name] = " ".join(element.itertext()).strip()
        for kind in schema.findall(f"{XS}complexType"):
            name = f"rie:{kind.attrib['name']}"
            extension = next(kind.iter(f"{XS}extension"))
            self.parent[name] = extension.attrib["base"]
            self.ours[name] = {}
            for held in kind.iter(f"{XS}element"):
                least, most = held.attrib["minOccurs"], held.attrib["maxOccurs"]
                often = {"01": "?", "11": "1", "0unbounded": "*", "1unbounded": "+"}
                self.ours[name][held.attrib["ref"]] = often[least + most]
                self.holds[name].append(held.attrib["ref"])

    def lineage(self, kind: str) -> list[str]:
        found = [kind]
        while self.parent.get(found[-1]):
            found.append(self.parent[found[-1]])
        return found

    def allowed(self, kind: str) -> list[str]:
        """Every property an object of a type may have in JSON, in the order of the XML: its own
        and those of its parent types, with what may stand in for an abstract one, and what an
        augmentation adds (which JSON has directly on the object: NDR 6.0, section 14.2.11)."""
        group = "Association" if kind.endswith("AssociationType") else "Object"
        held = [f"structures:{group}AugmentationPoint"]
        for one in reversed(self.lineage(kind)):
            held += self.holds[one]
        return [name for one in held for name in self._concrete(one)]

    def _concrete(self, name: str) -> list[str]:
        found = [name] if name in self.type_of and name not in self.abstract else []
        for other in self.instead[name]:
            if other.endswith("Augmentation"):
                found += [n for h in self.holds[self.type_of[other]] for n in self._concrete(h)]
            else:
                found += self._concrete(other)
        return found

    def value(self, kind: str) -> dict[str, Any] | None:
        """The JSON of a type that is a value, None of one that is an object."""
        while kind and kind not in VALUES:
            if kind in self.needs and self.simple.get(kind):
                raise SystemExit(f"{kind}: a value of it needs more than the value")
            if kind in self.codes:
                return {"enum": self.codes[kind]}
            kind = self.simple.get(kind) or self.parent.get(kind, "")
        return VALUES.get(kind)


def schema(model: Model) -> dict[str, Any]:
    types: dict[str, Any] = {}
    waiting = [model.type_of[MESSAGE]]
    while waiting:
        kind = waiting.pop()
        if kind in types:
            continue
        kept = {**model.ours.get(kind, {}), **KEPT.get(kind, {})}
        if not kept:
            raise SystemExit(f"{kind}: say what the message keeps of it")
        order = ["@id", *model.allowed(kind)]
        if strange := kept.keys() - set(order):
            raise SystemExit(f"{kind}: the model has no {', '.join(sorted(strange))} in it")
        properties: dict[str, Any] = {}
        for name in sorted(kept, key=order.index):
            if name == "@id":
                properties[name] = ID
                continue
            one = model.value(model.type_of[name])
            if one is None:
                one = {"$ref": f"#/$defs/{model.type_of[name]}"}
                waiting.append(model.type_of[name])
            many = kept[name] in "*+"
            properties[name] = {"type": "array", "minItems": 1, "items": one} if many else one
        types[kind] = {
            "type": "object",
            "properties": properties,
            "required": [name for name in properties if kept[name] in "1+"],
            "additionalProperties": False,
            "minProperties": 1,
        }
    if unused := KEPT.keys() - types.keys():
        raise SystemExit(f"never in the message: {', '.join(sorted(unused))}")
    used = sorted(
        {name.split(":")[0] for t in types.values() for name in t["properties"]} - {"@id"}
    )
    context = {prefix: {"const": model.namespaces[prefix]} for prefix in used}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": "Generated by scripts/niem_schema.py from NIEM 6.0 (6.0-ps02) and message.xsd. "
        "Includes names from the NIEM model, Copyright (c) OASIS Open 2025, CC BY 4.0.",
        "title": MESSAGE,
        "description": model.says[MESSAGE],
        "type": "object",
        "properties": {
            "@context": {
                "type": "object",
                "properties": context,
                "required": used,
                "additionalProperties": False,
            },
            MESSAGE: {"$ref": f"#/$defs/{model.type_of[MESSAGE]}"},
        },
        "required": ["@context", MESSAGE],
        "additionalProperties": False,
        "$defs": dict(sorted(types.items())),
    }


def read(name: str) -> list[dict[str, str]]:
    with urllib.request.urlopen(f"{RELEASE}{name}.csv", timeout=120) as response:  # noqa: S310 (fixed https URL)
        found = response.read()
    if hashlib.sha256(found).hexdigest() != SHA256[name]:
        raise SystemExit(f"{name}.csv isn't the one this was written against")
    return list(csv.DictReader(io.StringIO(found.decode("utf-8-sig"))))


def main(out: Path) -> None:
    with ThreadPoolExecutor() as pool:
        model = Model(dict(zip(SHA256, pool.map(read, SHA256), strict=True)))
    ours = ET.parse(MODEL).getroot()  # noqa: S314 (our own file)
    model.namespaces["rie"] = ours.attrib["targetNamespace"]
    model.add(ours)
    written = schema(model)
    out.write_text(json.dumps(written, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(written['$defs'])} types of NIEM 6.0 and the message")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
