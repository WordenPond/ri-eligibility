"""A SNAP household's notice read online (#42): docs/architecture/account-links.md#notices."""

import uuid

import pytest
from sqlalchemy.orm import Session

from app.models.determinations import Determination
from tests.test_my_notices import _give, _linked, _mine
from tests.test_representatives import snap
from tests.test_snap_determinations import (  # noqa: F401 (fixtures)
    Family,
    Mint,
    family,
    registered,
    reviewed,
)

pytestmark = pytest.mark.db


def test_a_household_notice_naming_someone_unseen_is_for_the_worker_to_give(
    family: Family,  # noqa: F811
    mint: Mint,
    db_session: Session,
) -> None:
    """A SNAP representative sees the applicant they act for, not the rest of the household
    (record-scope.md), so the household's notice, which names them all, isn't shown to them. The
    applicant, who sees everyone on the application they made, reads it."""
    api, worker = family.api, family.worker
    shown = family.file().complete().determine()
    decision = shown["determination_id"]
    row = db_session.get(Determination, uuid.UUID(decision))
    assert row is not None and row.other_person_ids
    person = str(row.person_id)
    given = _give(api, worker, decision)
    rep = api.post(f"/v1/people/{person}/representatives", json=snap(), headers=worker)
    assert rep.status_code == 201, rep.text
    lineage = rep.json()["lineage_id"]

    acting = _linked(api, mint, worker, person, kind="representative", representative=lineage)
    assert [n["notice_id"] for n in api.get(_mine(person), headers=acting).json()["notices"]] == [
        given["id"]
    ]
    refused = api.get(_mine(person, given["id"]), headers=acting)
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "name_missing"
    applicant = _linked(api, mint, worker, person)
    assert api.get(_mine(person, given["id"]), headers=applicant).status_code == 200
