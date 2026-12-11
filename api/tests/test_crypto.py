"""Field encryption and blind indexing."""

import base64

import pytest

from app.core.crypto import CryptoError, FieldCipher, StaticKeyProvider, default_key_provider

K_OLD = b"o" * 32
K_NEW = b"n" * 32
K_IDX = b"i" * 32


def _cipher(active: str = "new", keys: dict[str, bytes] | None = None) -> FieldCipher:
    return FieldCipher(
        StaticKeyProvider(keys=keys or {"old": K_OLD, "new": K_NEW}, active=active, index_key=K_IDX)
    )


def test_round_trip_and_token_format() -> None:
    c = _cipher()
    token = c.encrypt("900123456", "ctx-a")
    version, key_id, nonce, ct = token.split(":")
    assert (version, key_id) == ("v1", "new")
    assert len(base64.b64decode(nonce)) == 12
    assert len(base64.b64decode(ct)) == len("900123456") + 16  # GCM tag
    assert "900123456" not in token
    assert c.decrypt(token, "ctx-a") == "900123456"


def test_encryption_is_randomized() -> None:
    c = _cipher()
    assert c.encrypt("same", "ctx") != c.encrypt("same", "ctx")


def test_ciphertext_is_bound_to_its_context() -> None:
    c = _cipher()
    token = c.encrypt("900123456", "person_identifier|A|ssn")
    with pytest.raises(CryptoError, match="failed authentication"):
        c.decrypt(token, "person_identifier|B|ssn")


def test_tampering_is_detected() -> None:
    c = _cipher()
    v, k, nonce, ct = c.encrypt("900123456", "ctx").split(":")
    raw = bytearray(base64.b64decode(ct))
    raw[0] ^= 1
    with pytest.raises(CryptoError, match="failed authentication"):
        c.decrypt(":".join([v, k, nonce, base64.b64encode(bytes(raw)).decode()]), "ctx")


@pytest.mark.parametrize(
    ("token", "message"),
    [
        ("not-a-token", "malformed"),
        ("v1:new:abc", "malformed"),
        ("v9:new:AAAA:AAAA", "unsupported ciphertext version"),
        ("v1:gone:AAAA:AAAA", "unknown key id"),
        ("v1:new:!!!!:AAAA", "failed authentication"),
    ],
)
def test_bad_tokens_raise_crypto_error(token: str, message: str) -> None:
    with pytest.raises(CryptoError, match=message):
        _cipher().decrypt(token, "ctx")


def test_old_keys_still_decrypt_after_rotation() -> None:
    before = _cipher(active="old")
    token = before.encrypt("secret", "ctx")
    after = _cipher(active="new")
    assert after.key_id_of(token) == "old"
    assert after.needs_rotation(token)
    assert after.decrypt(token, "ctx") == "secret"
    assert not after.needs_rotation(after.encrypt("secret", "ctx"))


def test_blind_index_is_deterministic_keyed_and_domain_separated() -> None:
    c = _cipher()
    a = c.blind_index("900123456", "ssn")
    assert a == c.blind_index("900123456", "ssn")
    assert len(a) == 64 and all(ch in "0123456789abcdef" for ch in a)
    assert a != c.blind_index("900123457", "ssn")
    assert a != c.blind_index("900123456", "itin")
    other_key = FieldCipher(
        StaticKeyProvider(keys={"new": K_NEW}, active="new", index_key=b"j" * 32)
    )
    assert a != other_key.blind_index("900123456", "ssn")
    # Rotating encryption keys does not change the index.
    assert a == _cipher(active="old").blind_index("900123456", "ssn")


def test_key_provider_validation() -> None:
    with pytest.raises(ValueError, match="not in the key ring"):
        StaticKeyProvider(keys={"a": K_OLD}, active="b", index_key=K_IDX)
    with pytest.raises(ValueError, match="32 bytes"):
        StaticKeyProvider(keys={"a": b"short"}, active="a", index_key=K_IDX)
    with pytest.raises(ValueError, match="32 bytes"):
        StaticKeyProvider(keys={"a": K_OLD}, active="a", index_key=b"short")
    with pytest.raises(ValueError, match="must differ"):
        StaticKeyProvider(keys={"a": K_OLD}, active="a", index_key=K_OLD)


def test_default_provider_reads_settings() -> None:
    default_key_provider.cache_clear()
    p = default_key_provider()
    assert p.active_key_id == "t2"
    assert p.encryption_key("t2") == b"test-only-pii-key-not-secret-002"
    assert p.encryption_key("t-old") == b"test-only-old-key-not-secret-001"
    assert p.blind_index_key() == b"test-only-blind-index-not-secret"
    assert FieldCipher().decrypt(FieldCipher().encrypt("x", "c"), "c") == "x"
