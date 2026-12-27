# Person identity and identifier protection

Code: `api/app/models/person.py`, `api/app/services/person.py`, `api/app/services/identifiers.py`, `api/app/core/crypto.py`. Migration `0003`.

## Tables

| Table | Kind | Holds |
|---|---|---|
| `person` | anchor | id, status (`active`/`merged`), `merged_into_person_id`. **No personal data.** |
| `person_name` | evidence | legal / preferred / alias / maiden names |
| `person_demographic` | evidence | DOB, sex at birth, gender identity, language, interpreter need. Its `race` and `ethnicity` columns stay empty: a record has one source and one verification, and the date of birth is verified while nobody can verify those. They are the fact `race_ethnicity` ([fact-types.md](fact-types.md)) |
| `person_identifier` | evidence | SSN, ITIN, MBI, Medicaid ID, A-number, I-94, state client id (encrypted) |
| `identity_link` | MPI | source record → person, match method and score; unlinked rather than deleted |

Evidence tables are bitemporal (see [bitemporal-evidence.md](bitemporal-evidence.md)). Database rules enforce the following, at any valid date and as of any known time:

- one legal name and one preferred name per person;
- one demographics record per person;
- one identifier of each type per person;
- **an identifier value belongs to at most one person.**

## Identifier protection

Each identifier is normalized and validated (`identifiers.normalize`), then stored as:

- `value_ciphertext`: AES-256-GCM, format `v1:<key id>:<nonce>:<ciphertext>`. It is bound by associated data to `person_identifier|<person id>|<type>`, so a ciphertext copied to another person's row won't decrypt.
- `value_blind_index`: HMAC-SHA256 under a **separate** key, domain-separated by type, for exact-match lookup without decrypting.
- `last4`: for display and caseworker confirmation.

Plaintext never touches the database or logs. The log doesn't get the type either, because an A-number says that someone isn't a citizen (#139). `PersonService.reveal_identifier` is the only decryption path; read auditing (#19) will instrument it.

### Keys

| Setting | Purpose |
|---|---|
| `PII_KEYS` | JSON key ring `{id: base64 32-byte key}`; old ids stay for decryption |
| `PII_ACTIVE_KEY_ID` | Encrypts new values |
| `BLIND_INDEX_KEY` | HMAC key; must differ from every encryption key |

All three are required, and the app fails closed at startup if any is missing or malformed. Keys come through a `KeyProvider` (env today), which a cloud KMS can replace once hosting is decided (#10).

**Rotation:** add a new key id, make it active, then run `rotate_identifier` over rows whose `needs_rotation` is true. Each re-encryption is recorded as an evidence correction with the reason "key rotation". The blind index doesn't change. Retire the old key once no ciphertext references it.

**Blind-index key rotation** requires recomputing every index, because the values are deterministic by design. Treat that key as long-lived and store it in a KMS or HSM.

### Synthetic identifiers

Fixtures use SSN area 9xx with group 01–49, which the SSA never issues and which doesn't collide with ITIN ranges. `normalize` accepts these only when `ALLOW_SYNTHETIC_IDENTIFIERS=true`, and settings refuse that flag in production. Synthetic records therefore can't be loaded into a real deployment, and a real deployment rejects them like any never-issued SSN.

## Master person index (MPI)

- `link` attaches a source record to a person; merged people resolve to their survivor. Only one active link per source record is allowed.
- `merge(duplicate, survivor)` marks the duplicate merged and re-points its active links. **Evidence is never moved or rewritten**: readers follow `resolve()`.
- `unmerge` restores the record and moves back links that came from it, unless they've since been reassigned.

Matching algorithms (deterministic and probabilistic) come in a later issue. This layer only records decisions and keeps them reversible.
