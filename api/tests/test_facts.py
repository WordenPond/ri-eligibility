"""Fact-type registry: registration rules, validation, versioning, DB mirror and person facts."""

import uuid
from datetime import date
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts import (
    REGISTRY,
    DataClass,
    FactTypeRegistry,
    FactValidationError,
    RegistryError,
    UnknownFactTypeError,
    classified,
    most_restrictive,
)
from app.facts.__main__ import main
from app.models.facts import FactTypeRecord
from app.models.household import Address
from app.models.person import Person, PersonStatus
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, RegistryDriftError, sync_registry
from tests.db_helpers import RegisterFacts

# Tests of the registry and its store: they start empty, not with the seed (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("empty_stores")

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
START = date(2026, 1, 1)
MID = date(2026, 6, 1)


class HeatingV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fuel: Literal["oil", "gas", "electric"] = classified(DataClass.PUBLIC)
    supplier: str | None = classified(DataClass.PII, default=None)


class HeatingV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fuel: Literal["oil", "gas", "electric", "wood"] = classified(DataClass.PUBLIC)
    supplier: str | None = classified(DataClass.PII, default=None)
    monthly_cost: float = classified(DataClass.PII, ge=0)


def _registry(*versions: type[BaseModel]) -> FactTypeRegistry:
    r = FactTypeRegistry()
    for n, model in enumerate(versions, start=1):
        r.register("heating", n, model, f"heating v{n}")
    return r


# -- registration rules ---------------------------------------------------------------------


def test_register_and_get_versions() -> None:
    r = _registry(HeatingV1, HeatingV2)
    assert r.get("heating").version == 2
    assert r.get("heating", 1).model is HeatingV1
    assert [(ft.code, ft.version) for ft in r.all()] == [("heating", 1), ("heating", 2)]
    with pytest.raises(UnknownFactTypeError):
        r.get("nope")
    with pytest.raises(UnknownFactTypeError, match="heating v3"):
        r.get("heating", 3)


@pytest.mark.parametrize("version", [0, 2, 3])
def test_first_version_must_be_1(version: int) -> None:
    with pytest.raises(RegistryError, match="next version must be 1"):
        FactTypeRegistry().register("heating", version, HeatingV1, "x")


def test_versions_are_sequential_and_append_only() -> None:
    r = _registry(HeatingV1)
    with pytest.raises(RegistryError, match="next version must be 2"):
        r.register("heating", 1, HeatingV2, "redefine v1")
    with pytest.raises(RegistryError, match="next version must be 2"):
        r.register("heating", 3, HeatingV2, "skip")
    assert r.get("heating").version == 1


@pytest.mark.parametrize("code", ["Heating", "1heat", "h", "heat-ing", "x" * 51, ""])
def test_codes_are_snake_case(code: str) -> None:
    with pytest.raises(RegistryError, match="invalid fact type code"):
        FactTypeRegistry().register(code, 1, HeatingV1, "x")


def test_models_must_forbid_extra_fields() -> None:
    class Loose(BaseModel):
        fuel: str = classified(DataClass.PUBLIC)

    with pytest.raises(RegistryError, match="extra='forbid'"):
        FactTypeRegistry().register("loose", 1, Loose, "x")


def test_models_must_have_fields() -> None:
    class Empty(BaseModel):
        model_config = ConfigDict(extra="forbid")

    with pytest.raises(RegistryError, match="no fields"):
        FactTypeRegistry().register("empty", 1, Empty, "x")


def test_every_field_needs_a_data_class() -> None:
    class Unclassified(BaseModel):
        model_config = ConfigDict(extra="forbid")
        ok: str = classified(DataClass.PII)
        b_field: str = Field(description="no class")
        a_field: int = 0

    with pytest.raises(RegistryError, match=r"need a data class.*: a_field, b_field$"):
        FactTypeRegistry().register("unclassified", 1, Unclassified, "x")


def test_decorator_registers() -> None:
    r = FactTypeRegistry()
    decorated = r.fact_type("heating", 1, "decorated")(HeatingV1)
    assert decorated is HeatingV1
    assert r.get("heating").description == "decorated"


# -- classification -------------------------------------------------------------------------


def test_field_and_type_classification() -> None:
    ft = _registry(HeatingV1).get("heating")
    assert ft.field_classes == {"fuel": DataClass.PUBLIC, "supplier": DataClass.PII}
    assert ft.data_classes == {DataClass.PUBLIC, DataClass.PII}
    assert ft.data_class is DataClass.PII
    assert ft.json_schema["properties"]["supplier"]["x-data-class"] == "pii"


def test_most_restrictive_ordering() -> None:
    assert most_restrictive(set()) is DataClass.PUBLIC
    assert most_restrictive({DataClass.PII, DataClass.PHI}) is DataClass.PHI
    assert most_restrictive({DataClass.FTI, DataClass.PHI, DataClass.SSA}) is DataClass.FTI
    assert most_restrictive({DataClass.CFR42_PART2, DataClass.FTI}) is DataClass.CFR42_PART2


def test_classified_keeps_other_field_options() -> None:
    class M(BaseModel):
        model_config = ConfigDict(extra="forbid")
        x: int = classified(
            DataClass.PHI, default=3, ge=1, description="d", json_schema_extra={"k": "v"}
        )

    prop = M.model_json_schema()["properties"]["x"]
    assert (prop["x-data-class"], prop["k"], prop["description"], prop["default"]) == (
        "phi",
        "v",
        "d",
        3,
    )
    assert prop["minimum"] == 1


# -- validation ------------------------------------------------------------------------------


def test_validate_returns_json_ready_attributes() -> None:
    ft, clean = REGISTRY.validate("pregnancy", {"expected_due_date": date(2026, 9, 1)})
    assert (ft.code, ft.version) == ("pregnancy", 1)
    assert clean == {"expected_due_date": "2026-09-01", "number_expected": 1}


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ({"expected_due_date": "2026-09-01", "twins": True}, "twins: Extra inputs"),
        ({}, "expected_due_date: Field required"),
        ({"expected_due_date": "2026-09-01", "number_expected": 0}, "number_expected"),
        ({"expected_due_date": "2026-09-01", "number_expected": 9}, "number_expected"),
    ],
)
def test_validation_errors(data: dict[str, Any], fragment: str) -> None:
    with pytest.raises(FactValidationError, match=fragment) as exc:
        REGISTRY.validate("pregnancy", data)
    assert (exc.value.code, exc.value.version) == ("pregnancy", 1)
    assert exc.value.errors


def test_validation_errors_never_echo_values() -> None:
    secret = "SYNTHETIC-SECRET-VALUE-42"
    with pytest.raises(FactValidationError) as exc:
        REGISTRY.validate("student_status", {"level": secret, "enrollment": "full_time"})
    assert secret not in str(exc.value)
    assert "level" in str(exc.value)


def test_root_level_errors_are_labelled() -> None:
    with pytest.raises(FactValidationError, match=r"\(root\)"):
        REGISTRY.validate("pregnancy", "not a dict")  # type: ignore[arg-type]


def test_old_rows_parse_with_their_own_version() -> None:
    r = _registry(HeatingV1, HeatingV2)
    old = r.parse("heating", 1, {"fuel": "oil"})
    assert isinstance(old, HeatingV1)
    with pytest.raises(FactValidationError, match="monthly_cost"):
        r.validate("heating", {"fuel": "oil"})  # latest (v2) requires cost
    _, v1 = r.validate("heating", {"fuel": "oil"}, version=1)
    assert v1 == {"fuel": "oil", "supplier": None}


def test_stored_attributes_are_read_in_the_terms_of_the_latest_version() -> None:
    r = _registry(HeatingV1, HeatingV2)
    old: dict[str, Any] = {"fuel": "oil", "supplier": ""}
    assert r.current("heating", 1, old) == old  # nothing means something else now

    @r.upgrade("heating", 2)
    def empty_was_unknown(attributes: dict[str, Any]) -> dict[str, Any]:
        return attributes | {"supplier": attributes["supplier"] or None}

    assert r.current("heating", 1, old) == {"fuel": "oil", "supplier": None}
    assert old["supplier"] == ""  # what is stored stays as it is
    assert r.current("heating", 2, old) == old
    with pytest.raises(UnknownFactTypeError):
        r.upgrade("heating", 3)


def test_builtin_fact_types_are_registered_and_cited() -> None:
    codes = {ft.code for ft in REGISTRY.all()}
    assert {"pregnancy", "student_status"} <= codes
    assert REGISTRY.get("pregnancy").data_class is DataClass.PHI
    assert "435.603" in REGISTRY.get("pregnancy").description
    assert "273.5" in REGISTRY.get("student_status").description


# -- database mirror -------------------------------------------------------------------------


@pytest.mark.db
def test_sync_registers_missing_versions_once(owner_session: Session) -> None:
    first = sync_registry(owner_session, _registry(HeatingV1))
    owner_session.commit()
    assert (first.added, first.unchanged) == (["heating v1"], 0)
    second = sync_registry(owner_session, _registry(HeatingV1, HeatingV2))
    owner_session.commit()
    assert (second.added, second.unchanged) == (["heating v2"], 1)
    row = owner_session.get(FactTypeRecord, ("heating", 2))
    assert row is not None
    assert row.data_classes == ["pii", "public"]
    assert row.json_schema["properties"]["monthly_cost"]["x-data-class"] == "pii"


@pytest.mark.db
def test_sync_rejects_a_redefined_version(owner_session: Session) -> None:
    sync_registry(owner_session, _registry(HeatingV1))
    owner_session.commit()
    redefined = FactTypeRegistry()
    redefined.register("heating", 1, HeatingV2, "edited in place")
    with pytest.raises(RegistryDriftError, match="heating v1 differs"):
        sync_registry(owner_session, redefined)
    owner_session.rollback()


@pytest.mark.db
def test_registered_versions_and_addresses_are_immutable(owner_session: Session) -> None:
    sync_registry(owner_session, _registry(HeatingV1))
    owner_session.add(
        Address(
            line1="1 A ST",
            city="X",
            state="RI",
            zip5="02903",
            usps_validated=False,
            normalized_key="k",
        )
    )
    owner_session.commit()
    for sql, verb in [
        ("UPDATE fact_type SET description = 'x'", "update"),
        ("DELETE FROM fact_type", "delete"),
        ("TRUNCATE fact_type CASCADE", "truncate"),
        ("UPDATE address SET city = 'Y'", "update"),
        ("DELETE FROM address", "delete"),
    ]:
        with pytest.raises(DBAPIError, match=f"rows are immutable \\({verb} forbidden\\)"):
            owner_session.execute(text(sql))
        owner_session.rollback()
    assert owner_session.scalar(select(func.count()).select_from(FactTypeRecord)) == 1


# -- person facts ----------------------------------------------------------------------------


@pytest.fixture
def svc(db_session: Session, register_facts: RegisterFacts) -> PersonFactService:
    registry = _registry(HeatingV1)
    register_facts(registry)
    db_session.commit()
    return PersonFactService(db_session, registry)


def _person(db: Session) -> uuid.UUID:
    p = Person(status=PersonStatus.ACTIVE)
    db.add(p)
    db.commit()
    return p.id


@pytest.mark.db
def test_record_and_read_typed_facts(svc: PersonFactService) -> None:
    pid = _person(svc.session)
    row = svc.record(pid, "heating", {"fuel": "gas"}, SELF, START)
    svc.session.commit()
    assert (row.fact_type_code, row.fact_type_version) == ("heating", 1)
    assert row.attributes == {"fuel": "gas", "supplier": None}
    (typed,) = svc.as_of(pid, "heating", MID)
    assert typed.fact.id == row.id
    assert typed.fact_type.version == 1
    assert isinstance(typed.value, HeatingV1) and typed.value.fuel == "gas"
    assert svc.as_of(pid, "heating", date(2025, 1, 1)) == []
    assert svc.as_of(pid, "pregnancy", MID) == []


@pytest.mark.db
def test_invalid_attributes_never_reach_the_database(svc: PersonFactService) -> None:
    pid = _person(svc.session)
    with pytest.raises(FactValidationError, match="fuel"):
        svc.record(pid, "heating", {"fuel": "coal"}, SELF, START)
    with pytest.raises(UnknownFactTypeError):
        svc.record(pid, "unknown_type", {}, SELF, START)
    assert svc.facts.as_of(MID) == []


@pytest.mark.db
def test_unsynced_fact_types_are_rejected_by_the_database(db_session: Session) -> None:
    pid = _person(db_session)
    unsynced = PersonFactService(db_session, _registry(HeatingV1))  # never synced
    with pytest.raises(IntegrityError, match="fk_person_fact_fact_type"):
        unsynced.record(pid, "heating", {"fuel": "gas"}, SELF, START)
    db_session.rollback()


@pytest.mark.db
def test_database_requires_object_attributes(svc: PersonFactService) -> None:
    pid = _person(svc.session)
    with pytest.raises(IntegrityError, match="attributes_is_object"):
        svc.facts.record(
            SELF,
            START,
            person_id=pid,
            fact_type_code="heating",
            fact_type_version=1,
            attributes=["gas"],
        )
    svc.session.rollback()


@pytest.mark.db
def test_correction_upgrades_to_the_latest_version_and_keeps_history(
    svc: PersonFactService, register_facts: RegisterFacts
) -> None:
    pid = _person(svc.session)
    original = svc.record(pid, "heating", {"fuel": "oil"}, SELF, START)
    svc.session.commit()
    before = svc.session.scalar(select(func.now()))
    svc.session.commit()

    upgraded = _registry(HeatingV1, HeatingV2)
    register_facts(upgraded)
    svc.session.commit()
    v2 = PersonFactService(svc.session, upgraded)
    with pytest.raises(FactValidationError, match="monthly_cost"):
        v2.correct(original.fact_id, {"fuel": "wood"}, SELF)
    corrected = v2.correct(original.fact_id, {"fuel": "wood", "monthly_cost": 120.5}, SELF)
    svc.session.commit()

    assert corrected.fact_id == original.fact_id
    assert corrected.fact_type_version == 2
    (now,) = v2.as_of(pid, "heating", MID)
    assert isinstance(now.value, HeatingV2) and now.value.monthly_cost == 120.5
    (then,) = v2.as_of(pid, "heating", MID, known_at=before)
    assert isinstance(then.value, HeatingV1) and then.value.fuel == "oil"


# -- CLI -------------------------------------------------------------------------------------


def test_cli_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "pregnancy v1 [phi]" in out
    assert "student_status v1 [pii]" in out


def test_cli_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert main(["bogus"]) == 2
    assert "usage" in capsys.readouterr().err


@pytest.mark.db
def test_cli_sync(owner_session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    owner_session.execute(text("SET LOCAL rie.allow_purge = 'on'"))
    owner_session.execute(text("TRUNCATE fact_type CASCADE"))  # start from an empty registry
    owner_session.commit()
    assert main(["sync"]) == 0
    assert main(["sync"]) == 0
    out = capsys.readouterr().out
    n = len(REGISTRY.all())
    assert f"fact types: {n} added, 0 unchanged" in out
    assert "+ pregnancy v1" in out
    assert f"fact types: 0 added, {n} unchanged" in out


def test_immutable_ddl_creates_and_drops_both_triggers() -> None:
    from app.db.temporal_ddl import immutable_ddl

    create = immutable_ddl("t")
    assert create == [
        "CREATE TRIGGER tr_t_immutable BEFORE UPDATE OR DELETE ON t "
        "FOR EACH ROW EXECUTE FUNCTION rie_immutable_guard()",
        "CREATE TRIGGER tr_t_immutable_truncate BEFORE TRUNCATE ON t "
        "FOR EACH STATEMENT EXECUTE FUNCTION rie_immutable_guard()",
    ]
    assert immutable_ddl("t", drop=True) == [
        "DROP TRIGGER IF EXISTS tr_t_immutable ON t",
        "DROP TRIGGER IF EXISTS tr_t_immutable_truncate ON t",
    ]


@pytest.mark.db
def test_migrated_immutable_guard_matches_code(db_session: Session) -> None:
    from app.db.temporal_ddl import IMMUTABLE_FUNCTION

    deployed = db_session.scalar(
        text("SELECT prosrc FROM pg_proc WHERE proname = 'rie_immutable_guard'")
    )
    assert deployed is not None
    assert deployed.strip() == IMMUTABLE_FUNCTION.split("$$", 2)[1].strip()
