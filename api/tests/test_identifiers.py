"""Identifier normalization and validation."""

import pytest

from app.models.person import IdentifierType as T
from app.services.identifiers import (
    IdentifierValidationError,
    is_synthetic_ssn,
    last4,
    normalize,
)


def _ssn(area: str, group: str, serial: str) -> str:
    # Assembled at runtime so no realistic SSN literal appears in the repo.
    return "-".join([area, group, serial])


def test_synthetic_ssns_only_outside_production() -> None:
    raw = _ssn("900", "12", "3456")
    assert normalize(T.SSN, raw, allow_synthetic=True) == "900123456"
    with pytest.raises(IdentifierValidationError, match="area number is never issued"):
        normalize(T.SSN, raw)


def test_synthetic_range_excludes_itin_groups() -> None:
    assert is_synthetic_ssn("901490001")
    assert not is_synthetic_ssn("901500001")
    assert not is_synthetic_ssn("901000001")
    assert not is_synthetic_ssn("801490001")
    assert not is_synthetic_ssn("90149000")
    with pytest.raises(IdentifierValidationError):
        normalize(T.SSN, _ssn("901", "70", "0001"), allow_synthetic=True)


def test_issuable_ssn_is_accepted_and_normalized() -> None:
    assert normalize(T.SSN, " " + _ssn("123", "45", "6789") + " ") == "123456789"
    assert normalize(T.SSN, "123 45 6789") == "123456789"


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        (("000", "12", "3456"), "area"),
        (("666", "12", "3456"), "area"),
        (("123", "00", "3456"), "group or serial"),
        (("123", "45", "0000"), "group or serial"),
        (("123", "45", "678"), "9 digits"),
    ],
)
def test_never_issued_ssns_are_rejected(parts: tuple[str, str, str], message: str) -> None:
    with pytest.raises(IdentifierValidationError, match=message):
        normalize(T.SSN, _ssn(*parts), allow_synthetic=True)


def test_itin_requires_itin_group_ranges() -> None:
    assert normalize(T.ITIN, _ssn("912", "70", "1234")) == "912701234"
    for group in ("50", "65", "88", "90", "92", "94", "99"):
        assert normalize(T.ITIN, _ssn("912", group, "1234"))
    for bad in (
        _ssn("912", "49", "1234"),
        _ssn("912", "66", "1234"),
        _ssn("912", "89", "1234"),
        _ssn("912", "93", "1234"),
        _ssn("812", "70", "1234"),
    ):
        with pytest.raises(IdentifierValidationError, match="ITIN"):
            normalize(T.ITIN, bad)
    with pytest.raises(IdentifierValidationError, match="9 digits"):
        normalize(T.ITIN, "91270123")


def test_mbi_format() -> None:
    # The format example published by CMS.
    assert normalize(T.MEDICARE_MBI, "1eg4-te5-mk73") == "1EG4TE5MK73"
    for bad in ("0EG4TE5MK73", "1SG4TE5MK73", "1EG4TE5MK7", "1EG4TE5MK7Z", "1EGATE5MK73"):
        with pytest.raises(IdentifierValidationError, match="Medicare"):
            normalize(T.MEDICARE_MBI, bad)


def test_alien_number_is_zero_padded() -> None:
    assert normalize(T.ALIEN_NUMBER, "A1234567") == "001234567"
    assert normalize(T.ALIEN_NUMBER, "A-123-456-789") == "123456789"
    for bad in ("A123456", "A1234567890"):
        with pytest.raises(IdentifierValidationError, match="7 to 9"):
            normalize(T.ALIEN_NUMBER, bad)


def test_other_identifiers_are_alphanumeric() -> None:
    assert normalize(T.MEDICAID_ID, " ri-00 12ab ") == "RI0012AB"
    with pytest.raises(IdentifierValidationError, match="alphanumeric"):
        normalize(T.STATE_CLIENT_ID, "abc#1")
    with pytest.raises(IdentifierValidationError, match="alphanumeric"):
        normalize(T.I94_NUMBER, "A" * 41)
    assert normalize(T.I94_NUMBER, "A" * 40) == "A" * 40


def test_empty_identifier_is_rejected() -> None:
    with pytest.raises(IdentifierValidationError, match="empty"):
        normalize(T.SSN, "   ")


def test_last4() -> None:
    assert last4("900123456") == "3456"
