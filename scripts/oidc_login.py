#!/usr/bin/env python3
"""Sign in to the local Keycloak like a browser would (authorization code + PKCE) and print
the access token. Stdlib only; for smoke tests and manual API testing against SYNTHETIC
test users. Never point this at a real identity provider.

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
import urllib.error
import urllib.parse
import urllib.request

CLIENT_ID = "ri-eligibility-web"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # surface 302s so the code can be read from Location


def login(issuer: str, redirect_uri: str, user: str, password: str) -> str:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect)
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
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
    form = urllib.parse.urlencode({"username": user, "password": password}).encode()
    try:
        opener.open(html.unescape(match.group(1)), data=form, timeout=15)
    except urllib.error.HTTPError as exc:
        if exc.code != 302:
            raise
        location = exc.headers["Location"]
    else:
        raise SystemExit("sign-in failed (wrong user or password?)")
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
    args = parser.parse_args(argv)
    print(login(args.issuer, args.redirect, args.user, args.password))
    return 0


if __name__ == "__main__":
    sys.exit(main())
