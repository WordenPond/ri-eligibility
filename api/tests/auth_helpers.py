"""Shared constants and helpers for tests that call the API with tokens (fixtures: conftest)."""

ISSUER = "https://idp.test.invalid/realms/ri-eligibility"
AUDIENCE = "ri-eligibility-api"


def bearer(token: str, **headers: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **headers}
