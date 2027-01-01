"""scripts/e2e_scan.py finds a secret wherever a browser test's recordings can hold it."""

import base64
import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import e2e_scan

PASSWORD, OTP = "synthetic-password", "synthetic-otp"  # gitleaks:allow (made up here)


def _zip(name: str, data: bytes) -> bytes:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
    return packed.getvalue()


@pytest.fixture(autouse=True)
def secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_USER_PASSWORD", PASSWORD)
    monkeypatch.setenv("TEST_OTP_SECRET", OTP)


@pytest.mark.parametrize(
    "recorded",
    [
        f'Fill "{PASSWORD}"'.encode(),
        _zip("trace.trace", PASSWORD.encode() * 20),
        _zip("outer.zip", _zip("inner.json", PASSWORD.encode())),
        b'<script>"data:application/zip;base64,'
        + base64.b64encode(_zip("report.json", f'Fill "{PASSWORD}"'.encode()))
        + b'"</script>',
    ],
    ids=["plain", "trace", "nested", "report"],
)
def test_a_secret_is_found_and_never_printed(
    tmp_path: Path, recorded: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data/file").write_bytes(recorded)
    assert e2e_scan.main(str(tmp_path)) == 1
    printed = capsys.readouterr().out
    assert str(tmp_path / "data/file") in printed
    assert PASSWORD not in printed


def test_recordings_without_one_pass(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_bytes(_zip("a.json", b"Evaluate"))
    assert e2e_scan.main(str(tmp_path)) == 0


def test_no_recordings_or_no_secret_is_no_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="nothing was recorded"):
        e2e_scan.main(str(tmp_path))
    monkeypatch.setenv("TEST_OTP_SECRET", "")
    with pytest.raises(SystemExit, match="set TEST_USER_PASSWORD"):
        e2e_scan.main(str(tmp_path))
