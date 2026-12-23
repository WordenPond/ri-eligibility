#!/usr/bin/env python3
"""Codes of the synthetic test users' authenticator (RFC 6238 TOTP, as the realm's OTP policy:
HMAC-SHA1, 6 digits, 30 seconds). Stdlib only. Every sign-in needs a second factor; the test
users share one secret, from RIE_TEST_OTP_SECRET (dev) or DEPLOY_TEST_OTP_SECRET (.env.deploy).
Never use it with a real account.

    scripts/totp.py               # the code now, and for how many seconds it holds
    scripts/totp.py --uri worker1 # a link to add the test authenticator to an app
"""

import argparse
import base64
import hashlib
import hmac
import os
import struct
import sys
import time
import urllib.parse

PERIOD, DIGITS = 30, 6


def secret_from_env() -> str:
    for name in ("RIE_TEST_OTP_SECRET", "DEPLOY_TEST_OTP_SECRET"):
        if value := os.environ.get(name):
            return value
    raise SystemExit(
        "set RIE_TEST_OTP_SECRET or DEPLOY_TEST_OTP_SECRET (see .env.deploy)"
    )


def step(at: float | None = None) -> int:
    return int((time.time() if at is None else at) // PERIOD)


def code(secret: str, at_step: int) -> str:
    """Keycloak's key is the secret's UTF-8 bytes (what an app gets is their base32)."""
    digest = hmac.new(
        secret.encode(), struct.pack(">Q", at_step), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def uri(secret: str, user: str) -> str:
    key = base64.b32encode(secret.encode()).decode().rstrip("=")
    query = urllib.parse.urlencode(
        {"secret": key, "issuer": "ri-eligibility", "digits": DIGITS, "period": PERIOD}
    )
    return f"otpauth://totp/ri-eligibility:{urllib.parse.quote(user)}?{query}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--uri", metavar="USER", help="print an otpauth:// link for this user"
    )
    args = parser.parse_args(argv)
    secret = secret_from_env()
    if args.uri:
        print(uri(secret, args.uri))
    else:
        now = time.time()
        print(
            f"{code(secret, step(now))}  (for {PERIOD - int(now) % PERIOD} more seconds)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
