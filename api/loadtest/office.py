"""What every part of the load test shares: its own database, and signing in to it."""

import json
import time
from pathlib import Path
from typing import Any

import jwt
import psycopg
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings

DATABASE = "rie_load"
ISSUER = "https://idp.load.invalid/realms/ri-eligibility"
AUDIENCE = "ri-eligibility-api"
KEY_ID = "load-test"
WORKER = "load-worker-0000"  # who files and decides the examples; each copy gets its own worker


class NotTheLoadTestError(RuntimeError):
    """Refused: this isn't the load test's own database."""


def owner_dsn() -> str:
    """The owner's connection to the load test's database, and never to any other. It loads
    figures as if a person had reviewed them, and empties every table."""
    settings = get_settings()
    url = settings.owner_database_url
    if settings.is_production or (url.path or "").lstrip("/") != DATABASE:
        raise NotTheLoadTestError(f"the load test runs only on a database named {DATABASE}")
    return str(url)


def connect() -> psycopg.Connection[Any]:
    return psycopg.connect(owner_dsn())


def signing_key(work: Path) -> rsa.RSAPrivateKey:
    """The key that signs the load test's own sign-ins: made once, kept in its work folder."""
    path = work / "key.pem"
    if not path.exists():
        made = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        path.touch(mode=0o600)  # before the key is in it
        path.write_bytes(
            made.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    found = serialization.load_pem_private_key(path.read_bytes(), password=None)
    assert isinstance(found, rsa.RSAPrivateKey)  # noqa: S101 (made above)
    return found


def jwks(key: rsa.RSAPrivateKey) -> dict[str, Any]:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {"keys": [public | {"kid": KEY_ID, "use": "sig", "alg": "RS256"}]}


def token(
    key: rsa.RSAPrivateKey, sub: str, role: str = "eligibility_worker", hours: int = 12
) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "iat": now,
        "exp": now + hours * 3600,
        "roles": [role],
        "preferred_username": sub,
        "amr": ["pwd", "otp"],
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": KEY_ID})


def bearer(key: rsa.RSAPrivateKey, sub: str, role: str = "eligibility_worker") -> dict[str, str]:
    return {"Authorization": f"Bearer {token(key, sub, role)}"}
