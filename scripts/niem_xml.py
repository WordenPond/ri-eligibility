"""Checks a NIEM message against NIEM's own XML schemas (#49).

    python3 scripts/niem_xml.py MODEL MESSAGE...

A NIEM message has an equivalent in every format (NDR 6.0, section 3.1.3). NIEM publishes schemas
for XML only, so this writes each message (``python -m app.interop niem``) as the same message in
XML and has xmllint check it against the published schemas and ours (message.xsd). MODEL is a copy
of https://github.com/niemopen/niem-model at the tag 6.0-ps02. Nothing is sent anywhere, and the
XML is not kept.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent.parent / "api/app/interop/niem"
STRUCTURES = "https://docs.oasis-open.org/niemopen/ns/model/structures/6.0/"
# JSON has these directly on the object; XML has them in the element that adds them to its type
# (NDR 6.0, section 14.2.11).
ADDED_BY = {
    "hs:HealthInsurance": "hs:PersonAugmentation",
    "hs:ProgramEligibleStartDate": "hs:ProgramAugmentation",
    "hs:ProgramEligibleEndDate": "hs:ProgramAugmentation",
    "rie:EligibilityGroupText": "rie:ProgramAugmentation",
    "rie:HealthPlanID": "rie:HealthInsuranceAugmentation",
    "rie:VerificationStatusText": "rie:MetadataAugmentation",
}


def to_xml(message: dict[str, Any], schema: dict[str, Any]) -> ET.Element:
    context = message["@context"]

    def tag(name: str) -> str:
        prefix, local = name.split(":")
        return f"{{{context[prefix]}}}{local}"

    def fill(element: ET.Element, value: Any, said: dict[str, Any]) -> None:
        if "$ref" not in said:
            element.text = str(value).lower() if isinstance(value, bool) else value
            return
        kind = said["$ref"].split("/")[-1]
        group = "Association" if kind.endswith("AssociationType") else "Object"
        added: dict[str, ET.Element] = {}
        for name, allowed in schema["$defs"][kind]["properties"].items():
            if name not in value:
                continue
            if name == "@id":
                element.set(f"{{{STRUCTURES}}}uri", value[name])
                continue
            into, by = element, ADDED_BY.get(name)
            if name == "nc:Metadata":
                by = f"rie:{group}Augmentation"
            if by is not None:
                if by not in added:
                    added[by] = ET.SubElement(element, tag(by))
                into = added[by]
            many = allowed.get("type") == "array"
            for one in value[name] if many else [value[name]]:
                fill(ET.SubElement(into, tag(name)), one, allowed["items"] if many else allowed)

    [name] = message.keys() - {"@context"}
    root = ET.Element(tag(name))
    fill(root, message[name], schema["properties"][name])
    return root


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python3 scripts/niem_xml.py MODEL MESSAGE...", file=sys.stderr)
        return 2
    schema = json.loads((HERE / "message.schema.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as made:
        folder = Path(made)
        for published in (Path(argv[0]).resolve() / "xsd").iterdir():
            (folder / published.name).symlink_to(published)
        shutil.copy(HERE / "message.xsd", folder)
        written = []
        for number, path in enumerate(argv[1:], 1):
            message = json.loads(Path(path).read_text(encoding="utf-8"))
            written.append(folder / f"message-{number}.xml")
            ET.ElementTree(to_xml(message, schema)).write(written[-1], encoding="utf-8")
        command = ["xmllint", "--nonet", "--noout", "--schema", "message.xsd"]
        return subprocess.run([*command, *(p.name for p in written)], cwd=folder).returncode  # noqa: S603


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
