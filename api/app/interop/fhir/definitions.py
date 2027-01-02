"""What FHIR R4 allows, from HL7's own definitions (``make fhir-definitions``), and the check that
a resource keeps to it before it is written.

It covers what the mapping writes: which elements exist, how often each may occur, its type and
format, the codes of a required binding and of every code system the mapping names, which kinds of
resource a reference may name, and the rules FHIR states only in words for these resources. An
element whose content is defined as another element's is refused, since the mapping writes none,
and so is every extension but US Core's race and ethnicity of a patient.
"""

import json
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

FILE = Path(__file__).with_name("definitions.json")


@cache
def definitions() -> dict[str, Any]:
    read: dict[str, Any] = json.loads(FILE.read_text(encoding="utf-8"))
    return read


def display(system: str, code: str) -> str:
    """The code system's own words for a code; ``KeyError`` when it has no such code."""
    found: str = definitions()["systems"][system][code]
    return found


def us_core_display(url: str, part: str, system: str, code: str) -> str:
    """The same, for a code US Core's extension ``url`` takes in this ``part``."""
    found: str = definitions()["us_core"][url][part][system][code]
    return found


def problems(resource: dict[str, Any]) -> list[str]:
    """What FHIR R4 doesn't allow in a resource and the resources in it: the path of each element
    and what is wrong, never its value. Empty when it is valid."""
    return list(_resource(resource, str(resource.get("resourceType"))))


def _resource(resource: dict[str, Any], where: str) -> Iterator[str]:
    kind = str(resource.get("resourceType"))
    types = definitions()["types"]
    if kind not in types or "id" not in types[kind] or "meta" not in types[kind]:
        yield f"{where}: not a resource the mapping writes"
        return
    said = {name: value for name, value in resource.items() if name != "resourceType"}
    if kind == "Patient" and "extension" in said:
        yield from _us_core(said.pop("extension"), f"{where}.extension")
    yield from _elements(said, kind, "", where)
    yield from _rules(kind, resource, where)


def _us_core(extensions: Any, where: str) -> Iterator[str]:
    """US Core 6.1.0's race and ethnicity extensions: each once, with its categories, any number
    of detailed codes and one text."""
    known = definitions()["us_core"]
    seen = set()
    if not isinstance(extensions, list) or not extensions:
        yield f"{where}: a list expected"
        return
    for extension in extensions:
        url = extension.get("url") if isinstance(extension, dict) else None
        if url not in known or url in seen or extension.keys() != {"url", "extension"}:
            yield f"{where}: not US Core's race or ethnicity, once"
            continue
        seen.add(url)
        parts: dict[str, int] = {"ombCategory": 0, "detailed": 0, "text": 0}
        for part in extension["extension"]:
            name = part.get("url")
            if name not in parts:
                yield f"{where}: no such part"
                continue
            parts[name] += 1
            if name == "text":
                if part.keys() != {"url", "valueString"}:
                    yield f"{where}.text: a string expected"
                else:
                    yield from _primitive(part["valueString"], "string", {}, f"{where}.text")
                continue
            coding = part.get("valueCoding", {})
            codes = known[url][name].get(coding.get("system"), {})
            if part.keys() != {"url", "valueCoding"} or coding.get("code") not in codes:
                yield f"{where}.{name}: not a code of its required list"
            elif coding.get("display") != codes[coding["code"]]:
                yield f"{where}.{name}: not its system's display"
        if parts["ombCategory"] > known[url]["at_most"]:
            yield f"{where}: too many categories"
        if parts["text"] != 1:
            yield f"{where}: one text expected"


def _elements(said: dict[str, Any], kind: str, prefix: str, where: str) -> Iterator[str]:
    """The elements of a data type or resource, or of one of its parts (``prefix``)."""
    allowed: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for path, element in definitions()["types"][kind].items():
        if not path.startswith(prefix) or "." in path[len(prefix) :]:
            continue
        name = path[len(prefix) :]
        if name.endswith("[x]"):
            for choice in element["types"]:
                allowed[name[:-3] + choice[0].upper() + choice[1:]] = (path, choice, element)
        else:
            allowed[name] = (path, element["types"][0], element)
    if not said:
        yield f"{where}: empty"
    for name in said.keys() - allowed.keys():
        yield f"{where}.{name}: no such element"
    present: dict[str, int] = {}
    for name, (path, type_name, element) in allowed.items():
        present.setdefault(path, 0)
        if name not in said:
            continue
        present[path] += 1
        value, at = said[name], f"{where}.{name}"
        if (element["max"] == "1") is isinstance(value, list):
            yield f"{at}: {'one value' if element['max'] == '1' else 'a list'} expected"
            continue
        if value == []:
            yield f"{at}: empty"
        for one in value if isinstance(value, list) else [value]:
            yield from _value(one, kind, path, type_name, element, at)
    for path, count in present.items():
        if count < definitions()["types"][kind][path]["min"]:
            yield f"{where}.{path[len(prefix) :]}: required"
        if count > 1:
            yield f"{where}.{path[len(prefix) :]}: more than one choice"


def _value(
    value: Any, kind: str, path: str, type_name: str, element: dict[str, Any], at: str
) -> Iterator[str]:
    known = definitions()
    if type_name in known["primitives"]:
        yield from _primitive(value, type_name, element, at)
    elif not isinstance(value, dict):
        yield f"{at}: {type_name} expected"
    elif type_name == "Resource":
        yield from _resource(value, f"{at}({value.get('resourceType')})")
    elif type_name == "BackboneElement":
        yield from _elements(value, kind, f"{path}.", at)
    else:
        yield from _elements(value, type_name, "", at)
        yield from _data(value, type_name, element, at)


def _primitive(value: Any, type_name: str, element: dict[str, Any], at: str) -> Iterator[str]:
    if type_name == "boolean":
        if not isinstance(value, bool):
            yield f"{at}: boolean expected"
        return
    number = type_name in ("integer", "positiveInt", "unsignedInt", "decimal")
    if isinstance(value, bool) or not isinstance(value, (int, float) if number else str):
        yield f"{at}: {type_name} expected"
        return
    pattern = definitions()["primitives"][type_name]
    if not str(value).strip() or not re.fullmatch(pattern, str(value)):
        yield f"{at}: not a {type_name}"
    codes = element.get("codes")
    if codes is not None and value not in codes:
        yield f"{at}: not a code of its required list"


def _data(value: dict[str, Any], type_name: str, element: dict[str, Any], at: str) -> Iterator[str]:
    if type_name == "Coding":
        codes = definitions()["systems"].get(value.get("system"))
        if codes is not None and value.get("code") not in codes:
            yield f"{at}: not a code of its system"
        elif (
            codes is not None
            and value.get("display", codes[value["code"]]) != (codes[value["code"]])
        ):
            yield f"{at}: not its system's display"
    elif type_name == "Period" and value.get("start", "") > value.get("end", "9999"):
        yield f"{at}: ends before it starts"  # per-1
    elif type_name == "Reference":
        targets = element.get("targets", [])
        if targets and "Resource" not in targets and value.get("type", targets[0]) not in targets:
            yield f"{at}: may not refer to that kind of resource"


def _rules(kind: str, resource: dict[str, Any], where: str) -> Iterator[str]:
    """The invariants of these resources that a list of elements can't state."""
    if kind == "Consent" and not (resource.get("policy") or resource.get("policyRule")):
        yield f"{where}: either a policy or a policyRule"  # ppc-1
    if kind == "Consent" and "patient" not in resource:
        yield f"{where}: a patient"  # ppc-2 to ppc-5
    if kind == "Group" and resource.get("member") and resource.get("actual") is not True:
        yield f"{where}: only an actual group has members"  # grp-1
    if kind == "Bundle" and resource.get("type") == "collection":
        entries = resource.get("entry", [])
        urls = [entry.get("fullUrl") for entry in entries]
        if len(set(urls)) != len(urls) or None in urls:
            yield f"{where}: each entry has its own fullUrl"  # bdl-7
        if "total" in resource or any(
            entry.keys() & {"search", "request", "response"} for entry in entries
        ):
            yield f"{where}: nothing of a search or a transaction"  # bdl-1 to bdl-4
        there = {(e.get("fullUrl"), e.get("resource", {}).get("resourceType")) for e in entries}
        for at, reference in _references(entries, where):
            if (reference["reference"], reference.get("type")) not in there:
                yield f"{at}: refers to nothing in the bundle"


def _references(value: Any, at: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every reference to a resource by its address, wherever it is."""
    if isinstance(value, list):
        for one in value:
            yield from _references(one, at)
    elif isinstance(value, dict):
        if isinstance(value.get("reference"), str):
            yield at, value
        for name, one in value.items():
            yield from _references(one, f"{at}.{name}")
