"""The daily upload to the National Accuracy Clearinghouse, against a synthetic NAC (#37)."""

import uuid
from datetime import date

import pytest
from sqlalchemy.orm import Session

from app import nac as cli
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.models.person import IdentifierType, SexAtBirth
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.nac import (
    VULNERABLE,
    NacParticipant,
    NacRefusedError,
    NacUpload,
    NacUploads,
    SyntheticNac,
)
from app.services.person import DemographicsIn, NameIn, PersonService
from tests.db_helpers import RegisterFacts
from tests.test_determinations import _determine, setup  # noqa: F401 (a fixture)

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
WORKER = Provenance(source=EvidenceSource.CASEWORKER)
UPLOADED_ON = date(2026, 3, 10)
MARCH, APRIL = date(2026, 3, 1), date(2026, 4, 1)
BORN = date(1990, 5, 1)

Setup = tuple[DeterminationService, uuid.UUID]


@pytest.fixture(autouse=True)
def _facts(register_facts: RegisterFacts) -> None:
    register_facts(REGISTRY)


def _person(session: Session, given: str, ssn: str | None) -> uuid.UUID:
    people = PersonService(session)
    person = people.create_person(
        SELF,
        date(2026, 1, 1),
        NameIn(given_name=given, family_name="Synthetica"),
        DemographicsIn(date_of_birth=BORN, sex_at_birth=SexAtBirth.UNKNOWN),
    )
    if ssn:
        people.add_identifier(person.id, IdentifierType.SSN, ssn, SELF, date(2026, 1, 1))
    return person.id


def _approve(service: DeterminationService, person: uuid.UUID, start: date, end: date) -> None:
    service.grant(_determine(service, person), start, end)


def _vulnerable(session: Session, person: uuid.UUID, said: bool) -> None:
    PersonFactService(session).record(
        person, VULNERABLE, {"vulnerable": said, "found_by": "self_identified"}, SELF, MARCH
    )


def test_everyone_approved_for_the_month_is_sent_and_the_disclosure_recorded(
    setup: Setup,  # noqa: F811
) -> None:
    service, _ = setup
    session = service.session
    ana = _person(session, "Ana", "900-11-0001")
    ben = _person(session, "Ben", None)  # no number yet: sent without one (273.6)
    cal = _person(session, "Cal", "900-11-0003")
    dee = _person(session, "Dee", "900-11-0004")
    _approve(service, ana, MARCH, date(2026, 9, 1))
    _approve(service, ben, date(2026, 3, 31), APRIL)  # approved for one day of the month is enough
    _approve(service, cal, date(2026, 1, 1), MARCH)  # no longer approved
    _approve(service, dee, APRIL, date(2026, 9, 1))  # not yet
    _vulnerable(session, ana, True)
    session.commit()

    nac = SyntheticNac()
    done = NacUploads(session, nac).upload(UPLOADED_ON)

    (batch,) = nac.batches
    assert (batch.sent_on, batch.benefit_month) == (UPLOADED_ON, MARCH)
    assert sorted(batch.participants, key=lambda p: p.given_name) == [
        NacParticipant(str(ana), "Ana", "Synthetica", "900110001", BORN, vulnerable=True),
        NacParticipant(str(ben), "Ben", "Synthetica", None, BORN, vulnerable=False),
    ]
    assert (done.participants, done.without_number, done.vulnerable) == (2, 1, 1)
    assert done.without_name_or_birth_date == 0
    disclosed = {
        e.resource_type
        for e in default_audit_log().access_history(ana)
        if e.action.value == "read" and e.actor_id == "test-suite" and "given_name" in e.fields
    }
    assert disclosed >= {"person_name", "person_demographic", "person_identifier", "person_fact"}
    assert not any(
        "given_name" in e.fields for e in default_audit_log().access_history(cal)
    )  # nothing about someone who wasn't sent


def test_only_someone_who_is_vulnerable_is_flagged(setup: Setup) -> None:  # noqa: F811
    """Not someone who said no, nor someone nobody asked (272.18(b)(4)(i), (b)(5))."""
    service, _ = setup
    session = service.session
    said_no, not_asked = _person(session, "Eve", None), _person(session, "Fay", None)
    for person in (said_no, not_asked):
        _approve(service, person, MARCH, APRIL)
    _vulnerable(session, said_no, False)
    session.commit()
    nac = SyntheticNac()
    NacUploads(session, nac).upload(UPLOADED_ON)
    assert [p.vulnerable for p in nac.batches[0].participants] == [False, False]


def test_someone_without_a_name_or_birth_date_is_left_out_and_counted(setup: Setup) -> None:  # noqa: F811
    service, nobody = setup  # a person with nothing on record
    _approve(service, nobody, MARCH, APRIL)
    service.session.commit()
    nac = SyntheticNac()
    done = NacUploads(service.session, nac).upload(UPLOADED_ON)
    assert (done.participants, done.without_name_or_birth_date) == (0, 1)
    assert nac.batches[0].participants == ()


def _batch(ssn: str) -> NacUpload:
    one = NacParticipant(str(uuid.uuid4()), "Ana", "Synthetica", ssn, BORN, vulnerable=False)
    return NacUpload(UPLOADED_ON, MARCH, (one,))


def test_the_synthetic_nac_takes_no_real_number_and_never_runs_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nac = SyntheticNac()
    assert nac.upload(_batch("900110001")).accepted == 1
    with pytest.raises(NacRefusedError, match="only synthetic") as refused:
        nac.upload(_batch("123456789"))  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(NacRefusedError, match="production"):
        nac.upload(_batch("900110001"))
    assert len(nac.batches) == 1


@pytest.mark.parametrize("argv", [[], ["download"], ["upload", "March"], ["upload", "a", "b"]])
def test_the_command_explains_how_to_use_it(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 2
    assert "usage: python -m app.nac upload" in capsys.readouterr().err


def test_the_command_prints_counts_and_nothing_about_anyone(
    setup: Setup,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    service, _ = setup
    session = service.session
    ana = _person(session, "Ana", "900-11-0001")
    _approve(service, ana, MARCH, APRIL)
    _vulnerable(session, ana, True)
    session.commit()
    capsys.readouterr()  # what setting up wrote
    assert cli.main(["upload", UPLOADED_ON.isoformat()]) == 0
    out, err = capsys.readouterr()
    assert "NAC upload for March 2026 (synthetic NAC): 1 sent, 0 without" in out
    for told in (out, err):
        assert (
            not {"Ana", "Synthetica", "900110001", "1990", str(ana), "vulnerable"}
            & {word for word in told.replace(",", " ").split()}
            and "0001" not in told
        )


def test_the_command_refuses_in_production(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    assert cli.main(["upload", UPLOADED_ON.isoformat()]) == 1
    assert "does not run in production" in capsys.readouterr().err
