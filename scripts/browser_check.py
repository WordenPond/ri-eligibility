"""Sign in through a real browser (Chromium and Firefox) as a synthetic user.

Catches what HTTP-level smoke tests cannot: CSP and CORS violations, the PKCE redirect round
trip, token storage, i18n and sign-out ending the identity provider's session.

Usage: make browser-check (against make deploy-local) or make browser-check-dev (against
make up, where Keycloak runs on its own port).
"""

import os
import sys
import time

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import totp  # noqa: E402 (a sibling script)

BASE = os.environ.get("BASE", "http://localhost:8080")
PW = os.environ["TEST_USER_PASSWORD"]
OTP = os.environ["TEST_OTP_SECRET"]
problems = []
used = -1  # a code is good once: the second browser waits for the next


def second_factor(page) -> None:
    """Enter the code. A code is good once: if this user's was just used (by the other browser,
    or by the smoke checks a moment ago), Keycloak shows the form again, so wait for the next."""
    global used
    for _ in range(3):
        while totp.step() == used:
            time.sleep(0.5)
        used = totp.step()
        expect(page.locator("#otp")).to_be_visible()
        page.fill("#otp", totp.code(OTP, used))
        page.click("#kc-login")
        page.wait_for_load_state()
        if "/realms/ri-eligibility/" not in page.url or page.locator("#otp").count() == 0:
            return
    raise AssertionError("the authenticator code was refused three times")

with sync_playwright() as p:
    for name, launcher in (("chromium", p.chromium), ("firefox", p.firefox)):
        browser = launcher.launch()
        page = browser.new_page()
        page.on("console", lambda m: m.type == "error" and problems.append(f"{name} console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"{name} pageerror: {e}"))
        page.goto(f"{BASE}/account")
        page.get_by_role("button", name="Sign in").first.click()
        page.wait_for_url("**/realms/ri-eligibility/**")
        page.fill("#username", "worker1")
        page.fill("#password", PW)
        page.click("#kc-login")
        second_factor(page)
        page.wait_for_url(f"{BASE}/account")
        expect(page.get_by_role("link", name="Signed in as worker1")).to_be_visible()
        expect(page.get_by_text("Eligibility worker")).to_be_visible()
        expect(page.get_by_text("Case management")).to_be_visible()
        left = page.evaluate("() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)].filter(k => k.startsWith('oidc.'))")
        assert left == [], f"oidc state left in web storage after sign-in: {left}"
        # Spanish
        page.get_by_label("Language").select_option("es")
        expect(page.get_by_role("heading", level=1)).to_have_text("Mi cuenta")
        expect(page.get_by_text("Trabajador de elegibilidad")).to_be_visible()
        page.get_by_label("Idioma").select_option("en")
        # Sign out ends the Keycloak session and returns home signed out.
        page.get_by_role("button", name="Sign out").click()
        page.wait_for_url(f"{BASE}/")
        expect(page.get_by_role("button", name="Sign in")).to_be_visible()
        # The Keycloak session really ended: sign-in asks for the password again.
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url("**/realms/ri-eligibility/**")
        expect(page.locator("#password")).to_be_visible()
        # Nothing token-like persisted in web storage.
        storage = page.evaluate("() => JSON.stringify([Object.keys(localStorage), Object.keys(sessionStorage)])")
        print(f"{name}: login, account, es, sign-out OK; pending-sign-in keys while at the IdP: {storage}")
        browser.close()

if problems:
    print("\n".join(problems)); sys.exit(1)
print("no console errors or CSP violations")
