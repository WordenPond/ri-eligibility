"""Reads what FHIR R4 allows from HL7's own published package (#49).

    make fhir-definitions

Writes api/app/interop/fhir/definitions.json: for each resource the mapping writes, and each data
type they use, every element with how often it may occur, its types and, where the binding is
required, its codes; the format of each primitive type; and the codes of each code system the
mapping names. Run it only when the mapping needs another resource or code system, then read the
diff. FHIR R4 (4.0.1) itself no longer changes, and the package's checksum is checked.

Only HL7's public package is read (its license is CC0-1.0); nothing about anyone is sent.
"""

import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

PACKAGE = "https://packages.fhir.org/hl7.fhir.r4.core/4.0.1"
SHA256 = "ebd7731df7d36b5b7d39d5fb6c9d77b44bb7fe5742f1a2e87f164738c3289d44"
RESOURCES = (
    "Bundle",
    "Patient",
    "RelatedPerson",
    "Group",
    "Coverage",
    "Consent",
    "Provenance",
    "AuditEvent",
)
HL7 = "http://terminology.hl7.org/CodeSystem/"
# The CDC's race and ethnicity codes. HL7 publishes them as its v3-Race and v3-Ethnicity; US Core
# names CDC's own system, whose list HL7's package doesn't have.
CDCREC = "urn:oid:2.16.840.1.113883.6.238"
NULL_FLAVOR = f"{HL7}v3-NullFlavor"
# Code systems the mapping names, and the branch of each that is kept (None: all of it).
SYSTEMS = {
    "http://terminology.hl7.org/CodeSystem/v3-RoleCode": None,
    "http://terminology.hl7.org/CodeSystem/v3-RoleClass": None,
    "http://terminology.hl7.org/CodeSystem/v3-ActCode": "_ActCoverageTypeCode",
    "http://terminology.hl7.org/CodeSystem/v3-ActReason": "PurposeOfUse",
    "http://terminology.hl7.org/CodeSystem/v2-0203": None,
    "http://terminology.hl7.org/CodeSystem/coverage-class": None,
    "http://terminology.hl7.org/CodeSystem/subscriber-relationship": None,
    "http://terminology.hl7.org/CodeSystem/consentscope": None,
    "http://terminology.hl7.org/CodeSystem/provenance-participant-type": None,
}
# US Core 6.1.0 (package hl7.fhir.us.core) gives a patient's race and ethnicity as extensions: how
# many categories each may have. A category is a code at the top of CDC's list, or one of the
# null flavors of NLM's value set 2.16.840.1.113762.1.4.1021.102; a detailed code is one below.
US_CORE = "http://hl7.org/fhir/us/core/StructureDefinition/us-core-"
EXTENSIONS = {"race": ("v3-Race", 5), "ethnicity": ("v3-Ethnicity", 1)}
REGEX = "http://hl7.org/fhir/StructureDefinition/regex"


def codes(concepts: list[dict[str, Any]], under: str | None = None) -> dict[str, str]:
    """Every code and its display, in this branch or, without one, in all of the system."""
    found: dict[str, str] = {}
    for concept in concepts:
        children = concept.get("concept", [])
        if under is None or concept["code"] == under:
            found[concept["code"]] = concept.get("display", "")
            found |= codes(children)
        else:
            found |= codes(children, under)
    return found


def us_core(systems: dict[str, Any]) -> dict[str, Any]:
    """What US Core's race and ethnicity extensions take."""
    unknown = codes(systems[NULL_FLAVOR]["concept"])
    said = {}
    for name, (system, at_most) in EXTENSIONS.items():
        top = systems[HL7 + system]["concept"]
        said[US_CORE + name] = {
            "at_most": at_most,
            "ombCategory": {
                CDCREC: {c["code"]: c["display"] for c in top},
                NULL_FLAVOR: {code: unknown[code] for code in ("ASKU", "UNK")},
            },
            "detailed": {CDCREC: codes([below for c in top for below in c.get("concept", [])])},
        }
    return said


def main(out: Path) -> None:
    with urllib.request.urlopen(PACKAGE, timeout=120) as response:  # noqa: S310 (fixed https URL)
        packed = response.read()
    if hashlib.sha256(packed).hexdigest() != SHA256:
        raise SystemExit("the package isn't the one this was written against")
    structures: dict[str, Any] = {}
    systems: dict[str, Any] = {}
    value_sets: dict[str, Any] = {}
    with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
        for member in tar:
            name = Path(member.name).name
            kind = name.split("-")[0]
            if kind not in ("StructureDefinition", "CodeSystem", "ValueSet"):
                continue
            read = tar.extractfile(member)
            assert read is not None  # noqa: S101
            found = json.load(read)
            if kind == "StructureDefinition":
                structures[name.removeprefix("StructureDefinition-").removesuffix(".json")] = found
            else:
                (systems if kind == "CodeSystem" else value_sets)[found["url"]] = found

    def bound(url: str) -> list[str] | None:
        """The codes of a required binding, or None for one defined elsewhere (such as MIME)."""
        value_set = value_sets.get(url.split("|")[0])
        allowed: list[str] = []
        for part in value_set["compose"]["include"] if value_set else [{}]:
            system = systems.get(part.get("system", ""))
            if "concept" in part:
                allowed += [c["code"] for c in part["concept"]]
            elif system is not None and system["content"] == "complete" and "filter" not in part:
                allowed += codes(system["concept"])
            else:
                return None
        return sorted(allowed)

    types: dict[str, dict[str, Any]] = {}
    primitives: dict[str, str | None] = {}
    waiting = list(RESOURCES)
    while waiting:
        name = waiting.pop()
        if name in types or name in primitives or name in ("Resource", "BackboneElement"):
            continue
        definition = structures[name]
        elements = definition["snapshot"]["element"]
        if definition["kind"] == "primitive-type":
            patterns = [
                extension["valueString"]
                for element in elements
                for kind in element.get("type", [])
                for extension in kind.get("extension", [])
                if extension["url"] == REGEX
            ]
            primitives[name] = patterns[0] if patterns else None
            continue
        types[name] = {}
        for element in elements[1:]:
            path = element["path"].split(".", 1)[1]
            last = path.rsplit(".", 1)[-1]
            # Not written by the mapping, so refused rather than allowed unchecked.
            if last in ("extension", "modifierExtension", "contained", "text") and (
                last != "text" or definition["kind"] == "resource"
            ):
                continue
            kinds = [k["code"].rsplit("/", 1)[-1] for k in element.get("type", [])]
            kinds = ["string" if k == "System.String" else k for k in kinds]
            if not kinds:  # the same content as another element, which the mapping never needs
                continue
            entry: dict[str, Any] = {
                "min": element["min"],
                "max": element["max"],
                "types": kinds,
            }
            binding = element.get("binding", {})
            if binding.get("strength") == "required" and "code" in kinds:
                entry["codes"] = bound(binding["valueSet"])
            if targets := [
                target.rsplit("/", 1)[-1]
                for kind in element.get("type", [])
                for target in kind.get("targetProfile", [])
            ]:
                entry["targets"] = targets
            types[name][path] = entry
            waiting += kinds
    written = {
        "source": PACKAGE,
        "sha256": SHA256,
        "version": "4.0.1",
        "types": dict(sorted(types.items())),
        "primitives": dict(sorted(primitives.items())),
        "us_core": us_core(systems),
        "systems": {url: codes(systems[url]["concept"], under) for url, under in SYSTEMS.items()},
    }
    out.write_text(json.dumps(written, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(types)} types, {len(primitives)} primitive types, {len(SYSTEMS)} code systems")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
