"""Person identity service against the migrated schema (encryption, MPI, constraints)."""

import uuid
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import CryptoError, FieldCipher, StaticKeyProvider
from app.db.temporal import EvidenceSource
from app.models.person import (
    IdentifierType,
    MatchMethod,
    NameUse,
    Person,
    PersonIdentifier,
    PersonName,
    PersonStatus,
    SexAtBirth,
)
from app.services import person as person_module
from app.services.evidence import Provenance, TemporalConflictError
from app.services.identifiers import IdentifierValidationError
from app.services.person import (
    DemographicsIn,
    DuplicateIdentifierError,
    MergeError,
    NameIn,
    PersonNotFoundError,
    PersonService,
    identifier_context,
)

pytestmark = pytest.mark.db

SSN = IdentifierType.SSN
SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
START = date(2026, 1, 1)
# Synthetic SSNs (area 9xx, group 01-49).
SSN_A = "900-11-0001"
SSN_B = "900-11-0002"
TABLES = "identity_link, person_identifier, person_demographic, person_name, person"


@pytest.fixture
def session() -> Iterator[Session]:
    url = str(get_settings().database_url).replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        with Session(engine, expire_on_commit=False) as s:
            yield s
            s.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL rie.allow_purge = 'on'"))
            conn.execute(text(f"TRUNCATE {TABLES}"))
        engine.dispose()


@pytest.fixture
def svc(session: Session) -> PersonService:
    return PersonService(session)


def _person(svc: PersonService, given: str = "Ana") -> Person:
    p = svc.create_person(
        SELF,
        START,
        NameIn(given_name=f" {given} ", family_name="Synthetica"),
        DemographicsIn(
            date_of_birth=date(1990, 5, 1),
            sex_at_birth=SexAtBirth.FEMALE,
            race=["white"],
            preferred_language="es",
        ),
    )
    svc.session.commit()
    return p


# -- people --------------------------------------------------------------------------------


def test_create_person_records_names_and_demographics_as_evidence(svc: PersonService) -> None:
    p = _person(svc)
    assert p.status is PersonStatus.ACTIVE
    assert p.merged_into_person_id is None
    (name,) = svc.names.as_of(date(2026, 6, 1), person_id=p.id)
    assert (name.given_name, name.family_name, name.name_use) == (
        "Ana",
        "Synthetica",
        NameUse.LEGAL,
    )
    (demo,) = svc.demographics.as_of(date(2026, 6, 1), person_id=p.id)
    assert demo.date_of_birth == date(1990, 5, 1)
    assert demo.race == ["white"] and demo.ethnicity == []
    assert demo.preferred_language == "es" and demo.needs_interpreter is False
    assert svc.names.as_of(date(2025, 12, 31), person_id=p.id) == []


def test_person_row_holds_no_personal_data(svc: PersonService) -> None:
    assert sorted(c.name for c in Person.__table__.columns) == [
        "created_at",
        "id",
        "merged_into_person_id",
        "status",
    ]


def test_get_unknown_person_raises(svc: PersonService) -> None:
    with pytest.raises(PersonNotFoundError):
        svc.get(uuid.uuid4())


def test_one_legal_name_at_a_time_but_many_aliases(svc: PersonService) -> None:
    p = _person(svc)
    svc.add_name(p.id, SELF, START, NameIn("Annie", "S", name_use=NameUse.ALIAS))
    svc.add_name(p.id, SELF, START, NameIn("A", "S", name_use=NameUse.ALIAS))
    svc.add_name(p.id, SELF, START, NameIn("Ani", "S", name_use=NameUse.PREFERRED))
    svc.session.commit()
    assert len(svc.names.as_of(date(2026, 6, 1), person_id=p.id)) == 4
    with pytest.raises(IntegrityError, match="one_legal_and_preferred"):
        svc.add_name(p.id, SELF, date(2026, 3, 1), NameIn("Other", "Name"))
    svc.session.rollback()


def test_legal_name_change_keeps_history(svc: PersonService) -> None:
    p = _person(svc)
    (legal,) = svc.names.as_of(START, person_id=p.id)
    svc.names.change(legal.lineage_id, date(2026, 7, 1), SELF, family_name="Married")
    svc.session.commit()
    (before,) = svc.names.as_of(date(2026, 6, 30), person_id=p.id)
    (after,) = svc.names.as_of(date(2026, 7, 1), person_id=p.id)
    assert (before.family_name, after.family_name) == ("Synthetica", "Married")


def test_one_demographics_record_at_a_time(svc: PersonService) -> None:
    p = _person(svc)
    with pytest.raises(IntegrityError, match="one_per_person"):
        svc.demographics.record(
            SELF,
            date(2026, 2, 1),
            person_id=p.id,
            date_of_birth=date(1990, 1, 1),
            sex_at_birth=SexAtBirth.UNKNOWN,
            race=[],
            ethnicity=[],
            preferred_language="en",
            needs_interpreter=False,
        )
    svc.session.rollback()


# -- identifiers ---------------------------------------------------------------------------


def test_identifier_is_stored_encrypted_and_revealed_only_on_request(
    svc: PersonService,
) -> None:
    p = _person(svc)
    row = svc.add_identifier(p.id, SSN, SSN_A, SELF, START)
    svc.session.commit()
    stored = svc.session.execute(
        text("SELECT value_ciphertext, value_blind_index, last4 FROM person_identifier")
    ).one()
    assert "900110001" not in stored.value_ciphertext
    assert "900110001" not in stored.value_blind_index
    assert stored.last4 == "0001"
    assert stored.value_ciphertext.startswith("v1:t2:")
    assert svc.reveal_identifier(row) == "900110001"


def test_lookup_by_identifier_uses_the_blind_index(svc: PersonService) -> None:
    ana, ben = _person(svc), _person(svc, "Ben")
    svc.add_identifier(ana.id, SSN, SSN_A, SELF, START)
    svc.add_identifier(ben.id, SSN, SSN_B, SELF, START)
    svc.session.commit()
    assert [p.id for p in svc.find_people_by_identifier(SSN, "900 11 0001")] == [ana.id]
    assert [p.id for p in svc.find_people_by_identifier(SSN, SSN_B)] == [ben.id]
    assert svc.find_people_by_identifier(SSN, "900-11-0003") == []
    assert svc.find_people_by_identifier(SSN, SSN_A, on=date(2025, 1, 1)) == []
    # The same digits as a different identifier type do not match.
    assert svc.find_people_by_identifier(IdentifierType.MEDICAID_ID, "900110001") == []


def test_ciphertext_moved_to_another_person_cannot_be_decrypted(svc: PersonService) -> None:
    ana, ben = _person(svc), _person(svc, "Ben")
    original = svc.add_identifier(ana.id, SSN, SSN_A, SELF, START)
    svc.session.commit()
    forged = svc.identifiers.record(
        SELF,
        START,
        person_id=ben.id,
        id_type=SSN,
        value_ciphertext=original.value_ciphertext,
        value_blind_index="0" * 64,
        last4="0001",
        issuer=None,
    )
    with pytest.raises(CryptoError):
        svc.reveal_identifier(forged)
    svc.session.rollback()


def test_identifier_cannot_belong_to_two_people_at_once(svc: PersonService) -> None:
    ana, ben = _person(svc), _person(svc, "Ben")
    first = svc.add_identifier(ana.id, SSN, SSN_A, SELF, START)
    svc.session.commit()
    with pytest.raises(DuplicateIdentifierError, match="another person"):
        svc.add_identifier(ben.id, SSN, SSN_A, SELF, date(2026, 6, 1))
    svc.session.rollback()
    # Once Ana's ends, the value may be recorded for someone else afterwards.
    svc.identifiers.end(first.lineage_id, date(2026, 6, 1), SELF)
    svc.session.commit()
    svc.add_identifier(ben.id, SSN, SSN_A, SELF, date(2026, 6, 1))
    svc.session.commit()
    assert [p.id for p in svc.find_people_by_identifier(SSN, SSN_A, date(2026, 5, 31))] == [ana.id]
    assert [p.id for p in svc.find_people_by_identifier(SSN, SSN_A, date(2026, 6, 1))] == [ben.id]


def test_one_identifier_of_each_type_per_person(svc: PersonService) -> None:
    p = _person(svc)
    svc.add_identifier(p.id, SSN, SSN_A, SELF, START)
    svc.add_identifier(
        p.id, IdentifierType.MEDICARE_MBI, "1EG4-TE5-MK73", SELF, START, issuer="CMS"
    )
    svc.session.commit()
    with pytest.raises(IntegrityError, match="one_per_type") as exc:
        svc.add_identifier(p.id, SSN, SSN_B, SELF, date(2026, 2, 1))
    assert not isinstance(exc.value, (DuplicateIdentifierError, TemporalConflictError))
    svc.session.rollback()


def test_invalid_or_synthetic_identifiers_rejected_in_production_mode(
    session: Session,
) -> None:
    prod = PersonService(session, allow_synthetic=False)
    p = _person(prod)
    with pytest.raises(IdentifierValidationError):
        prod.add_identifier(p.id, SSN, SSN_A, SELF, START)
    with pytest.raises(IdentifierValidationError):
        prod.find_people_by_identifier(SSN, SSN_A)
    assert PersonService(session).allow_synthetic is True  # from settings in tests


def test_key_rotation_reencrypts_as_a_correction(session: Session) -> None:
    keys = {"t-old": b"o" * 32, "t2": b"n" * 32}
    old = PersonService(session, FieldCipher(StaticKeyProvider(keys, "t-old", b"i" * 32)))
    new = PersonService(session, FieldCipher(StaticKeyProvider(keys, "t2", b"i" * 32)))
    p = _person(old)
    row = old.add_identifier(p.id, SSN, SSN_A, SELF, START)
    session.commit()
    assert row.value_ciphertext.startswith("v1:t-old:")

    rotated = new.rotate_identifier(row)
    session.commit()
    assert rotated is not None
    assert rotated.value_ciphertext.startswith("v1:t2:")
    assert rotated.fact_id == row.fact_id
    assert rotated.change_reason == "key rotation"
    assert rotated.source is EvidenceSource.SELF_ATTESTED
    assert rotated.value_blind_index == row.value_blind_index
    assert new.reveal_identifier(rotated) == "900110001"
    assert len(new.identifiers.history(row.fact_id)) == 2
    assert new.rotate_identifier(rotated) is None


def test_service_logs_ids_never_identifier_values(
    svc: PersonService, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def info(self, event: str, **kw: Any) -> None:
            events.append((event, kw))

    monkeypatch.setattr(person_module, "log", Recorder())
    p = _person(svc)
    svc.add_identifier(p.id, SSN, SSN_A, SELF, START)
    assert [e for e, _ in events] == ["person_created", "identifier_added"]
    blob = repr(events)
    for pii in ("900110001", "0001", "Ana", "Synthetica", "1990"):
        assert pii not in blob


# -- master person index -------------------------------------------------------------------


def test_link_and_unlink_source_records(svc: PersonService) -> None:
    p = _person(svc)
    link = svc.link("intake", "app-1", p.id, MatchMethod.DETERMINISTIC, 1.0)
    svc.session.commit()
    assert svc.active_link("intake", "app-1") == link
    assert svc.active_link("intake", "app-2") is None
    with pytest.raises(IntegrityError, match="uq_identity_link_active_source_record"):
        svc.link("intake", "app-1", p.id, MatchMethod.MANUAL)
    svc.session.rollback()
    svc.unlink(link, "wrong person")
    svc.session.commit()
    assert link.unlinked_at is not None and link.unlink_reason == "wrong person"
    assert svc.active_link("intake", "app-1") is None
    relinked = svc.link("intake", "app-1", p.id, MatchMethod.PROBABILISTIC, 0.9731)
    svc.session.commit()
    assert svc.active_link("intake", "app-1") == relinked


def test_merge_redirects_links_and_resolution(svc: PersonService) -> None:
    dup, survivor = _person(svc), _person(svc, "Ana2")
    svc.link("intake", "app-1", dup.id, MatchMethod.DETERMINISTIC)
    svc.link("legacy", "L-9", survivor.id, MatchMethod.DETERMINISTIC)
    svc.session.commit()

    assert svc.merge(dup.id, survivor.id, "same person").id == survivor.id
    svc.session.commit()
    merged = svc.get(dup.id)
    assert merged.status is PersonStatus.MERGED
    assert merged.merged_into_person_id == survivor.id
    assert svc.resolve(dup.id).id == survivor.id
    moved = svc.active_link("intake", "app-1")
    assert moved is not None and moved.person_id == survivor.id
    assert moved.match_method is MatchMethod.MANUAL
    # Links to a merged record land on the survivor.
    assert svc.link("intake", "app-7", dup.id, MatchMethod.MANUAL).person_id == survivor.id
    # Evidence is never moved: history stays on the duplicate.
    assert len(svc.names.as_of(START, person_id=dup.id)) == 1


def test_merge_chains_resolve_to_the_final_survivor(svc: PersonService) -> None:
    a, b, c = _person(svc, "A"), _person(svc, "B"), _person(svc, "C")
    svc.merge(b.id, c.id, "dup")
    svc.merge(a.id, b.id, "dup")  # b is merged, so a goes straight to c
    svc.session.commit()
    assert svc.get(a.id).merged_into_person_id == c.id
    assert svc.resolve(a.id).id == c.id


def test_merge_rejects_self_and_repeat(svc: PersonService) -> None:
    a, b = _person(svc, "A"), _person(svc, "B")
    with pytest.raises(MergeError, match="into itself"):
        svc.merge(a.id, a.id, "x")
    svc.merge(a.id, b.id, "dup")
    svc.session.commit()
    with pytest.raises(MergeError, match="already merged"):
        svc.merge(a.id, b.id, "again")
    with pytest.raises(MergeError, match="into itself"):
        svc.merge(b.id, a.id, "reverse")  # a resolves to b


def test_unmerge_restores_record_and_links(svc: PersonService) -> None:
    dup, survivor = _person(svc), _person(svc, "Ana2")
    svc.link("intake", "app-1", dup.id, MatchMethod.DETERMINISTIC)
    svc.link("legacy", "L-9", survivor.id, MatchMethod.DETERMINISTIC)
    svc.session.commit()
    svc.merge(dup.id, survivor.id, "dup")
    svc.session.commit()

    restored = svc.unmerge(dup.id, "different people")
    svc.session.commit()
    assert restored.status is PersonStatus.ACTIVE
    assert restored.merged_into_person_id is None
    back = svc.active_link("intake", "app-1")
    assert back is not None and back.person_id == dup.id
    kept = svc.active_link("legacy", "L-9")
    assert kept is not None and kept.person_id == survivor.id
    with pytest.raises(MergeError, match="not merged"):
        svc.unmerge(dup.id, "again")


def test_unmerge_leaves_links_that_were_since_reassigned(svc: PersonService) -> None:
    dup, survivor, other = _person(svc), _person(svc, "S"), _person(svc, "O")
    svc.link("intake", "app-1", dup.id, MatchMethod.DETERMINISTIC)
    svc.session.commit()
    svc.merge(dup.id, survivor.id, "dup")
    current = svc.active_link("intake", "app-1")
    assert current is not None
    svc.unlink(current, "reassigned")
    svc.link("intake", "app-1", other.id, MatchMethod.MANUAL)
    svc.session.commit()
    svc.unmerge(dup.id, "undo")
    svc.session.commit()
    still = svc.active_link("intake", "app-1")
    assert still is not None and still.person_id == other.id


def test_database_enforces_merge_consistency(session: Session) -> None:
    p = Person(status=PersonStatus.MERGED)
    session.add(p)
    with pytest.raises(IntegrityError, match="ck_person_merged_has_target"):
        session.flush()
    session.rollback()
    q = Person(status=PersonStatus.ACTIVE)
    session.add(q)
    session.flush()
    with pytest.raises(IntegrityError, match="ck_person_not_merged_into_self"):
        session.execute(text("UPDATE person SET status = 'merged', merged_into_person_id = id"))
    session.rollback()


def test_identifier_context_binds_person_and_type() -> None:
    pid = uuid.UUID("00000000-0000-4000-8000-000000000009")
    assert identifier_context(pid, SSN) == f"person_identifier|{pid}|ssn"
    assert identifier_context(pid, SSN) != identifier_context(pid, IdentifierType.ITIN)


def test_models_are_exported() -> None:
    import app.models as models

    assert models.PersonName is PersonName
    assert models.PersonIdentifier is PersonIdentifier
    assert set(models.__all__) >= {"Person", "IdentityLink", "PersonDemographic"}
    assert select(Person).column_descriptions[0]["entity"] is Person
