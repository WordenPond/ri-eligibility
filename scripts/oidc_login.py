#!/usr/bin/env python3
"""Sign in to the local Keycloak like a browser would (authorization code + PKCE) and print
the access token. Stdlib only; for smoke tests and manual API testing against SYNTHETIC
test users. Never point this at a real identity provider.

Every sign-in needs a second factor: after the password it answers the authenticator code
page with the test users' code (scripts/totp.py; the secret from --otp-secret or the
environment). A code is good once, so if this user's was just used it waits for the next.

    scripts/oidc_login.py --issuer http://localhost:8081/realms/ri-eligibility \\
        --redirect http://localhost:5173/ --user worker1 --password "$PW"
"""

import argparse
import base64
import hashlib
import html
import http.cookiejar
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import totp

CLIENT_ID = "ri-eligibility-web"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # surface 302s so the code can be read from Location


def _redirected(
    opener: urllib.request.OpenerDirector, action: str, form: dict[str, str]
) -> str:
    """The Location of the 302 a form post ends with, or the page it shows instead."""
    data = urllib.parse.urlencode(form).encode()
    try:
        page = opener.open(html.unescape(action), data=data, timeout=15).read().decode()
    except urllib.error.HTTPError as exc:
        if exc.code != 302:
            raise
        return str(exc.headers["Location"])
    return page


def _second_factor(
    opener: urllib.request.OpenerDirector, page: str, secret: str
) -> str:
    """Answer the code page; a code already used (by another sign-in of this user just now) is
    refused, so then wait for the next one. Up to three periods."""
    for _ in range(3):
        match = re.search(
            r'<form[^>]*id="kc-otp-login-form"[^>]*action="([^"]+)"', page
        )
        if 'id="kc-totp-settings-form"' in page:
            raise SystemExit(
                "this user has no second factor: set one up in a browser first"
            )
        if not match:
            raise SystemExit("sign-in failed (wrong user or password?)")
        now = totp.step()
        page = _redirected(opener, match.group(1), {"otp": totp.code(secret, now)})
        if not page.startswith("<"):
            return page
        while totp.step() == now:
            time.sleep(0.5)
    raise SystemExit("the authenticator code was refused")


# Keycloak's pages after a right password: a code, setting up an authenticator, a passkey.
SECOND_FACTOR_FORMS = ("kc-otp-login-form", "kc-totp-settings-form", "webauth")


class SecondFactorAskedError(Exception):
    """The password was right, and a second factor was asked for (``--password-only``)."""


def login(
    issuer: str, redirect_uri: str, user: str, password: str, otp_secret: str | None
) -> str:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar), _NoRedirect
    )
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    auth = f"{issuer}/protocol/openid-connect/auth?" + urllib.parse.urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid",
            "state": secrets.token_urlsafe(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    page = opener.open(auth, timeout=15).read().decode()
    # Keycloak marks its session cookies Secure. Browsers still send those to http://localhost
    # (a secure context); Python's cookie jar does not, so clear the flag for local testing.
    for cookie in jar:
        cookie.secure = False
    match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
    if not match:
        raise SystemExit("login form not found (is the realm imported?)")
    location = _redirected(
        opener, match.group(1), {"username": user, "password": password}
    )
    if not location.startswith(("<", redirect_uri)):
        # Keycloak's own next step, such as setting up an authenticator (a required action).
        location = opener.open(location, timeout=15).read().decode()
    if location.startswith("<"):
        if otp_secret is None:
            if any(f'id="{form}"' in location for form in SECOND_FACTOR_FORMS):
                raise SecondFactorAskedError
            raise SystemExit("sign-in failed (wrong user or password?)")
        location = _second_factor(opener, location, otp_secret)
    code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get("code")
    if not code:
        raise SystemExit("no authorization code in redirect")
    token = urllib.request.urlopen(
        f"{issuer}/protocol/openid-connect/token",
        data=urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "code": code[0],
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            }
        ).encode(),
        timeout=15,
    )
    return str(json.load(token)["access_token"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--redirect", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument(
        "--otp-secret", help="default: RIE_TEST_OTP_SECRET or DEPLOY_TEST_OTP_SECRET"
    )
    parser.add_argument(
        "--password-only",
        action="store_true",
        help="stop after the password: exit 3 if a second factor is asked for, 0 with a token",
    )
    args = parser.parse_args(argv)
    secret = None if args.password_only else args.otp_secret or totp.secret_from_env()
    try:
        print(login(args.issuer, args.redirect, args.user, args.password, secret))
    except SecondFactorAskedError:
        print("a second factor is asked for", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
