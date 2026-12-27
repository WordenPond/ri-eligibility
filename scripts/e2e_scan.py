#!/usr/bin/env python3
"""Fails when what a run of the browser tests recorded holds the test users' password or
authenticator secret (docs/architecture/end-to-end-tests.md). Playwright titles a step with what
was typed, keeps it in a trace, and packs both in archives, so look inside those too. Stdlib only.

    TEST_USER_PASSWORD=... TEST_OTP_SECRET=... scripts/e2e_scan.py e2e/playwright-report
"""

import base64
import io
import os
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

SECRETS = ("TEST_USER_PASSWORD", "TEST_OTP_SECRET")
EMBEDDED = re.compile(rb"data:application/zip;base64,([A-Za-z0-9+/=]+)")


def contents(name: str, data: bytes) -> Iterator[tuple[str, bytes]]:
    """A file, and every file packed in it."""
    yield name, data
    archives = [base64.b64decode(found) for found in EMBEDDED.findall(data)]
    if data.startswith(b"PK"):
        archives.append(data)
    for archive in archives:
        with zipfile.ZipFile(io.BytesIO(archive)) as packed:
            for inner in packed.namelist():
                yield from contents(f"{name}!{inner}", packed.read(inner))


def leaks(folder: Path, secrets: dict[str, str]) -> list[str]:
    """Which secret is in which file. Never the secret itself."""
    return [
        f"{secret} is in {name}"
        for path in sorted(folder.rglob("*"))
        if path.is_file()
        for name, data in contents(str(path), path.read_bytes())
        for secret, value in secrets.items()
        if value.encode() in data
    ]


def main(folder: str) -> int:
    secrets = {name: os.environ[name] for name in SECRETS}
    if not all(secrets.values()):
        raise SystemExit(f"set {' and '.join(SECRETS)}")
    if not any(Path(folder).rglob("*")):
        raise SystemExit(f"nothing was recorded in {folder}")
    found = leaks(Path(folder), secrets)
    print("\n".join(found) or "No password or authenticator secret in the recordings.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
