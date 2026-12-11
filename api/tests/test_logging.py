from app.core.logging import REDACTED, redact_pii


def test_redacts_sensitive_keys() -> None:
    out = redact_pii(None, "info", {"event": "x", "ssn": "000-12-3456", "first_name": "Ann"})
    assert out["ssn"] == REDACTED
    assert out["first_name"] == REDACTED
    assert out["event"] == "x"


def test_scrubs_ssn_patterns_in_values_and_nested_structures() -> None:
    out = redact_pii(
        None,
        "info",
        {"event": "lookup 900-12-3456 failed", "ctx": {"note": "ref 666123456", "dob": "x"}},
    )
    assert "900-12-3456" not in out["event"]
    assert out["ctx"]["note"] == f"ref {REDACTED}"
    assert out["ctx"]["dob"] == REDACTED


def test_leaves_uuids_and_ids_alone() -> None:
    pid = "3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b"
    out = redact_pii(None, "info", {"event": "ok", "person_id": pid})
    assert out["person_id"] == pid
