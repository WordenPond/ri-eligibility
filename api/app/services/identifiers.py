"""Normalization and validation of government/program identifiers.

Validation follows the issuing agency's public format rules. In production, values in the
ranges our synthetic data uses (SSN area 9xx, group 01-49) are rejected like any other
invalid SSN, so synthetic records cannot enter a real deployment. Outside production,
``allow_synthetic`` admits exactly that range.
"""

import re

from app.models.person import IdentifierType


class IdentifierValidationError(ValueError):
    pass


_DIGITS = re.compile(r"\D")
# CMS Medicare Beneficiary Identifier: 11 chars; letters exclude S, L, O, I, B, Z.
_MBI_ALPHA = "ACDEFGHJKMNPQRTUVWXY"
_MBI = re.compile(
    rf"^[1-9][{_MBI_ALPHA}][{_MBI_ALPHA}0-9][0-9][{_MBI_ALPHA}][{_MBI_ALPHA}0-9][0-9]"
    rf"[{_MBI_ALPHA}][{_MBI_ALPHA}][0-9][0-9]$"
)
# IRS ITIN: area 9xx with these group ranges.
_ITIN_GROUPS = set(range(50, 66)) | set(range(70, 89)) | set(range(90, 93)) | set(range(94, 100))


def is_synthetic_ssn(digits: str) -> bool:
    """The synthetic range used by this project's fixtures: area 9xx, group 01-49."""
    return len(digits) == 9 and digits[0] == "9" and 1 <= int(digits[3:5]) <= 49


def _nine_digits(raw: str, label: str) -> str:
    digits = _DIGITS.sub("", raw)
    if len(digits) != 9:
        raise IdentifierValidationError(f"{label} must have 9 digits")
    return digits


def _validate_ssn(digits: str, allow_synthetic: bool) -> None:
    if allow_synthetic and is_synthetic_ssn(digits):
        return
    area, group, serial = digits[:3], digits[3:5], digits[5:]
    if area in {"000", "666"} or area.startswith("9"):
        raise IdentifierValidationError("SSN area number is never issued")
    if group == "00" or serial == "0000":
        raise IdentifierValidationError("SSN group or serial number is never issued")


def normalize(id_type: IdentifierType, raw: str, *, allow_synthetic: bool = False) -> str:
    """Return the canonical form of ``raw`` or raise :class:`IdentifierValidationError`."""
    value = raw.strip()
    if not value:
        raise IdentifierValidationError("identifier is empty")
    match id_type:
        case IdentifierType.SSN:
            digits = _nine_digits(value, "SSN")
            _validate_ssn(digits, allow_synthetic)
            return digits
        case IdentifierType.ITIN:
            digits = _nine_digits(value, "ITIN")
            if digits[0] != "9" or int(digits[3:5]) not in _ITIN_GROUPS:
                raise IdentifierValidationError("not a valid ITIN range")
            return digits
        case IdentifierType.MEDICARE_MBI:
            mbi = value.replace("-", "").replace(" ", "").upper()
            if not _MBI.match(mbi):
                raise IdentifierValidationError("not a valid Medicare Beneficiary Identifier")
            return mbi
        case IdentifierType.ALIEN_NUMBER:
            digits = _DIGITS.sub("", value)
            if not 7 <= len(digits) <= 9:
                raise IdentifierValidationError("A-number must have 7 to 9 digits")
            return digits.zfill(9)
        case _:
            canonical = re.sub(r"[\s-]", "", value).upper()
            if not canonical.isalnum() or len(canonical) > 40:
                raise IdentifierValidationError("identifier must be alphanumeric, max 40")
            return canonical


def last4(canonical: str) -> str:
    return canonical[-4:]
