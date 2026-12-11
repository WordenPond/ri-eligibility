"""Household graph: relationships, residence, groups and tax facts against real Postgres."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.models.household import (
    INVERSE,
    LEGAL_TYPES,
    Address,
    FilingStatus,
    LivingArrangement,
    Relationship,
    RelationshipCategory,
    RelationshipType,
    ResidenceType,
    category_of,
)
from app.models.person import Person, PersonStatus
from app.services.evidence import Provenance
from app.services.household import (
    AddressIn,
    GraphConflictError,
    GraphError,
    HouseholdGraph,
    address_key,
    normalize_address,
)

pytestmark = pytest.mark.db

R = RelationshipType
SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
START = date(2026, 1, 1)
MID = date(2026, 6, 1)
HOME = ResidenceType.HOME
PRIVATE = LivingArrangement.PRIVATE_RESIDENCE
MAIN_ST = AddressIn(line1="12 Main Street", city="Providence", state="RI", zip5="02903")


@pytest.fixture
def g(db_session: Session) -> HouseholdGraph:
    return HouseholdGraph(db_session)


def _people(g: HouseholdGraph, n: int) -> list[uuid.UUID]:
    people = [Person(status=PersonStatus.ACTIVE) for _ in range(n)]
    g.session.add_all(people)
    g.session.commit()
    return [p.id for p in people]


def _ordered(g: HouseholdGraph) -> tuple[uuid.UUID, uuid.UUID]:
    """Two people as (low id, high id), to test storage from both directions."""
    a, b = _people(g, 2)
    return (a, b) if a < b else (b, a)


def _commit(g: HouseholdGraph) -> None:
    g.session.commit()


def _conflict_then_rollback(g: HouseholdGraph, call: object, match: str) -> None:
    with pytest.raises(GraphConflictError, match=match):
        call()  # type: ignore[operator]
    g.session.rollback()


# -- relationship type algebra --------------------------------------------------------------


def test_every_relationship_type_has_an_inverse_that_round_trips() -> None:
    assert set(INVERSE) == set(RelationshipType)
    for t in RelationshipType:
        assert INVERSE[INVERSE[t]] is t
    assert INVERSE[R.PARENT] is R.CHILD
    assert INVERSE[R.CARETAKER_RELATIVE] is R.CARED_FOR_CHILD
    assert INVERSE[R.SPOUSE] is R.SPOUSE
    for t in RelationshipType:  # inverses stay in the same category
        assert category_of(t) is category_of(INVERSE[t])


def test_categories() -> None:
    assert category_of(R.LEGAL_GUARDIAN) is RelationshipCategory.LEGAL
    assert category_of(R.GRANDPARENT) is RelationshipCategory.FAMILY
    assert {t for t in RelationshipType if category_of(t) is RelationshipCategory.LEGAL} == set(
        LEGAL_TYPES
    )


# -- relationships --------------------------------------------------------------------------


@pytest.mark.parametrize("parent_is_low", [True, False])
def test_relationship_reads_correctly_from_both_sides(
    g: HouseholdGraph, parent_is_low: bool
) -> None:
    low, high = _ordered(g)
    parent, child = (low, high) if parent_is_low else (high, low)
    g.relate(parent, child, R.PARENT, SELF, START)
    _commit(g)

    (stored,) = g.relationships.as_of(MID)
    assert (stored.from_person_id, stored.to_person_id) == (low, high)
    assert stored.rel_type is (R.PARENT if parent_is_low else R.CHILD)
    assert stored.rel_category is RelationshipCategory.FAMILY

    (seen_by_child,) = g.relationships_of(child, MID)
    assert (seen_by_child.person_id, seen_by_child.rel_type) == (parent, R.PARENT)
    (seen_by_parent,) = g.relationships_of(parent, MID)
    assert (seen_by_parent.person_id, seen_by_parent.rel_type) == (child, R.CHILD)
    assert g.relationship_between(parent, child, MID) == {R.PARENT}
    assert g.relationship_between(child, parent, MID) == {R.CHILD}


def test_inverse_is_enforced_one_fact_per_pair(g: HouseholdGraph) -> None:
    a, b = _people(g, 2)
    g.relate(a, b, R.PARENT, SELF, START)
    _commit(g)
    # Recording the same fact from the other side is the same pair: a conflict, not a
    # second (possibly contradictory) row.
    _conflict_then_rollback(
        g, lambda: g.relate(b, a, R.CHILD, SELF, MID), "already have a relationship"
    )
    _conflict_then_rollback(
        g, lambda: g.relate(b, a, R.SIBLING, SELF, MID), "already have a relationship"
    )


def test_family_and_legal_relationships_coexist(g: HouseholdGraph) -> None:
    grandma, kid = _people(g, 2)
    g.relate(grandma, kid, R.GRANDPARENT, SELF, START)
    g.relate(grandma, kid, R.LEGAL_GUARDIAN, SELF, START)
    _commit(g)
    assert g.relationship_between(grandma, kid, MID) == {R.GRANDPARENT, R.LEGAL_GUARDIAN}
    assert g.relationship_between(kid, grandma, MID) == {R.GRANDCHILD, R.WARD}


def test_divorce_ends_the_marriage_but_history_replays(g: HouseholdGraph) -> None:
    a, b, c = _people(g, 3)
    marriage = g.relate(a, b, R.SPOUSE, SELF, date(2020, 6, 1))
    g.relate(a, c, R.SIBLING, SELF, date(1990, 1, 1))
    _commit(g)
    before = g.session.scalar(select(func.now()))
    _commit(g)
    g.relationships.end(marriage.lineage_id, date(2026, 3, 1), SELF)
    _commit(g)
    assert g.relationship_between(a, b, date(2026, 2, 28)) == {R.SPOUSE}
    assert g.relationship_between(a, b, date(2026, 3, 1)) == set()
    assert {r.person_id for r in g.relationships_of(a, MID)} == {c}
    assert g.relationship_between(a, b, MID, known_at=before) == {R.SPOUSE}


def test_relationship_input_errors(g: HouseholdGraph) -> None:
    (a,) = _people(g, 1)
    with pytest.raises(GraphError, match="themselves"):
        g.relate(a, a, R.SPOUSE, SELF, START)
    with pytest.raises(IntegrityError, match="fk_relationship"):  # not a "conflict"
        g.relate(a, uuid.uuid4(), R.SPOUSE, SELF, START)
    g.session.rollback()


def test_database_rejects_non_canonical_or_miscategorized_rows(g: HouseholdGraph) -> None:
    low, high = _ordered(g)

    def insert(from_id: uuid.UUID, to_id: uuid.UUID, rel_type: str, category: str) -> None:
        g.session.execute(
            text(
                "INSERT INTO relationship (id, fact_id, lineage_id, valid_period, source, "
                "verification_status, from_person_id, to_person_id, rel_type, rel_category) "
                "VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), "
                "daterange('2026-01-01', NULL), 'synthetic', 'unverified', :f, :t, :r, :c)"
            ),
            {"f": from_id, "t": to_id, "r": rel_type, "c": category},
        )

    with pytest.raises(IntegrityError, match="canonical_order"):
        insert(high, low, "spouse", "family")
    g.session.rollback()
    with pytest.raises(IntegrityError, match="category_matches_type"):
        insert(low, high, "legal_guardian", "family")
    g.session.rollback()
    with pytest.raises(IntegrityError, match="category_matches_type"):
        insert(low, high, "spouse", "legal")
    g.session.rollback()
    assert g.session.scalar(select(func.count()).select_from(Relationship)) == 0


# -- addresses ------------------------------------------------------------------------------


def test_address_normalization() -> None:
    n = normalize_address(
        AddressIn(
            line1=" 12  Main Street. ",
            line2="Apartment #3",
            city="east providence",
            state="ri",
            zip5=" 02914 ",
            zip4="1234",
        )
    )
    assert (n.line1, n.line2, n.city, n.state, n.zip5, n.zip4) == (
        "12 MAIN ST",
        "APT #3",
        "E PROVIDENCE",
        "RI",
        "02914",
        "1234",
    )
    assert address_key(n) == "12 MAIN ST|APT #3|E PROVIDENCE|RI|02914"
    assert normalize_address(AddressIn("1 A St", "X", "RI", "02903", line2="  ")).line2 is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"state": "Rhode Island"}, "2-letter"),
        ({"zip5": "2903"}, "5 digits"),
        ({"zip5": "0290A"}, "5 digits"),
        ({"zip4": "12"}, "4 digits"),
        ({"line1": " . "}, "required"),
        ({"city": ""}, "required"),
    ],
)
def test_address_validation(overrides: dict[str, str], message: str) -> None:
    fields = {"line1": "1 Main St", "city": "Providence", "state": "RI", "zip5": "02903"}
    fields.update(overrides)
    with pytest.raises(GraphError, match=message):
        normalize_address(AddressIn(**fields))


def test_addresses_are_deduplicated(g: HouseholdGraph) -> None:
    first = g.address(MAIN_ST)
    again = g.address(
        AddressIn(line1="12 MAIN ST", city="providence", state="RI", zip5="02903", zip4="0001")
    )
    other = g.address(AddressIn(line1="14 Main St", city="Providence", state="RI", zip5="02903"))
    _commit(g)
    assert again.id == first.id
    assert other.id != first.id
    assert g.session.scalar(select(func.count()).select_from(Address)) == 2


def test_database_validates_address_formats(g: HouseholdGraph) -> None:
    with pytest.raises(IntegrityError, match="ck_address_zip5_format"):
        g.session.add(
            Address(
                line1="X",
                city="Y",
                state="RI",
                zip5="ABCDE",
                usps_validated=False,
                normalized_key="k1",
            )
        )
        g.session.flush()
    g.session.rollback()
    with pytest.raises(IntegrityError, match="ck_address_county_fips_format"):
        g.session.add(
            Address(
                line1="X",
                city="Y",
                state="RI",
                zip5="02903",
                county_fips="44",
                usps_validated=False,
                normalized_key="k2",
            )
        )
        g.session.flush()
    g.session.rollback()


# -- residence and co-residence ------------------------------------------------------------


def test_residence_home_and_mailing(g: HouseholdGraph) -> None:
    (p,) = _people(g, 1)
    home = g.address(MAIN_ST)
    po_box = g.address(AddressIn(line1="PO Box 5", city="Providence", state="RI", zip5="02901"))
    g.set_residence(p, home.id, HOME, PRIVATE, SELF, START)
    g.set_residence(p, po_box.id, ResidenceType.MAILING, PRIVATE, SELF, START)
    _commit(g)
    found = g.home(p, MID)
    assert found is not None and found.address_id == home.id
    assert g.home(p, date(2025, 1, 1)) is None
    _conflict_then_rollback(
        g,
        lambda: g.set_residence(p, po_box.id, HOME, PRIVATE, SELF, MID),
        "already has a residence of this type",
    )


def test_only_homeless_home_residence_may_omit_address(g: HouseholdGraph) -> None:
    (p,) = _people(g, 1)
    row = g.set_residence(p, None, HOME, LivingArrangement.HOMELESS, SELF, START)
    assert row.address_id is None
    for rtype, arrangement in [
        (ResidenceType.MAILING, LivingArrangement.HOMELESS),
        (HOME, LivingArrangement.SHELTER),
    ]:
        with pytest.raises(GraphError, match="homeless"):
            g.set_residence(p, None, rtype, arrangement, SELF, date(2027, 1, 1))
    g.session.rollback()
    with pytest.raises(IntegrityError, match="address_unless_homeless"):
        g.session.execute(
            text(
                "INSERT INTO residence (id, fact_id, lineage_id, valid_period, source, "
                "verification_status, person_id, residence_type, living_arrangement) VALUES "
                "(gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), "
                "daterange('2026-01-01', NULL), 'synthetic', 'unverified', :p, 'home', "
                "'shelter')"
            ),
            {"p": p},
        )
    g.session.rollback()


def test_co_residence_from_shared_home_address(g: HouseholdGraph) -> None:
    a, b, c, mailing_only = _people(g, 4)
    main = g.address(MAIN_ST)
    elsewhere = g.address(AddressIn("9 Elm St", "Cranston", "RI", "02910"))
    g.set_residence(a, main.id, HOME, PRIVATE, SELF, START)
    g.set_residence(b, main.id, HOME, PRIVATE, SELF, START, date(2026, 4, 1))  # moves out
    g.set_residence(c, elsewhere.id, HOME, PRIVATE, SELF, START)
    g.set_residence(mailing_only, main.id, ResidenceType.MAILING, PRIVATE, SELF, START)
    _commit(g)
    assert g.co_residents(a, date(2026, 3, 1)) == {b}
    assert g.co_residents(a, MID) == set()
    assert g.co_residents(c, MID) == set()


def test_homeless_people_are_not_co_resident_by_address(g: HouseholdGraph) -> None:
    a, b = _people(g, 2)
    g.set_residence(a, None, HOME, LivingArrangement.HOMELESS, SELF, START)
    g.set_residence(b, None, HOME, LivingArrangement.HOMELESS, SELF, START)
    _commit(g)
    assert g.co_residents(a, MID) == set()
    # ...but can be recorded as living together explicitly.
    g.form_living_group([a, b], SELF, START)
    _commit(g)
    assert g.co_residents(a, MID) == {b}
    assert g.co_residents(b, MID) == {a}


def test_co_residence_combines_living_group_and_address(g: HouseholdGraph) -> None:
    a, b, c, d = _people(g, 4)
    main = g.address(MAIN_ST)
    g.set_residence(a, main.id, HOME, PRIVATE, SELF, START)
    g.set_residence(b, main.id, HOME, PRIVATE, SELF, START)
    g.form_living_group([a, c], SELF, START)  # c's address is unknown
    _commit(g)
    assert g.co_residents(a, MID) == {b, c}
    assert g.co_residents(d, MID) == set()


# -- living and meal groups ----------------------------------------------------------------


def test_one_living_group_at_a_time_and_leaving(g: HouseholdGraph) -> None:
    a, b, c = _people(g, 3)
    first = g.form_living_group([a, b], SELF, START)
    second = g.form_living_group([c], SELF, START)
    _commit(g)
    _conflict_then_rollback(
        g,
        lambda: g.join_living_group(second.id, a, SELF, MID),
        "already in a living group",
    )
    (membership,) = g.living_members.as_of(MID, person_id=a, living_group_id=first.id)
    g.leave_group(membership, MID, SELF)
    _commit(g)
    g.join_living_group(second.id, a, SELF, MID)
    _commit(g)
    assert g.co_residents(a, date(2026, 5, 31)) == {b}
    assert g.co_residents(a, MID) == {c}


def test_meal_groups(g: HouseholdGraph) -> None:
    a, b, roommate = _people(g, 3)
    g.form_living_group([a, b, roommate], SELF, START)
    meals = g.form_meal_group([a, b], SELF, START)
    _commit(g)
    # The roommate lives with them but buys and cooks separately (7 CFR 273.1(a)).
    assert g.meal_group_of(a, MID) == {a, b}
    assert g.meal_group_of(roommate, MID) == {roommate}
    assert g.co_residents(roommate, MID) == {a, b}
    _conflict_then_rollback(
        g,
        lambda: g.join_meal_group(g.form_meal_group([], SELF, START).id, a, SELF, MID),
        "already in a meal group",
    )
    (membership,) = g.meal_members.as_of(MID, person_id=b, meal_group_id=meals.id)
    g.leave_group(membership, date(2026, 7, 1), SELF)
    _commit(g)
    assert g.meal_group_of(a, date(2026, 7, 1)) == {a}
    assert g.meal_group_of(b, date(2026, 7, 1)) == {b}


def test_parental_control(g: HouseholdGraph) -> None:
    kid, aunt, uncle = _people(g, 3)
    g.set_parental_control(kid, aunt, SELF, START)
    g.set_parental_control(kid, uncle, SELF, START)
    _commit(g)
    assert g.controllers_of(kid, MID) == {aunt, uncle}
    assert g.controllers_of(aunt, MID) == set()
    with pytest.raises(GraphError, match="own parental control"):
        g.set_parental_control(kid, kid, SELF, START)
    _conflict_then_rollback(
        g,
        lambda: g.set_parental_control(kid, aunt, SELF, MID),
        "parental-control fact already exists",
    )
    with pytest.raises(IntegrityError, match="ck_parental_control_not_self"):
        g.parental_controls.record(SELF, START, child_person_id=kid, controlling_person_id=kid)
    g.session.rollback()


# -- tax facts ------------------------------------------------------------------------------


def test_filing_intents(g: HouseholdGraph) -> None:
    filer, non_filer = _people(g, 2)
    g.record_filing_intent(filer, 2026, FilingStatus.HEAD_OF_HOUSEHOLD, SELF, START)
    g.record_filing_intent(non_filer, 2026, None, SELF, START)
    _commit(g)
    intent = g.filing_intent(filer, 2026, MID)
    assert intent is not None
    assert intent.expects_to_file is True
    assert intent.filing_status is FilingStatus.HEAD_OF_HOUSEHOLD
    assert intent.joint_filer_person_id is None
    none = g.filing_intent(non_filer, 2026, MID)
    assert none is not None and none.expects_to_file is False and none.filing_status is None
    assert g.filing_intent(filer, 2027, MID) is None
    g.record_filing_intent(filer, 2027, FilingStatus.SINGLE, SELF, START)  # other year is fine
    _commit(g)
    _conflict_then_rollback(
        g,
        lambda: g.record_filing_intent(filer, 2026, FilingStatus.SINGLE, SELF, MID),
        "already has a filing intent",
    )


def test_joint_filing_is_recorded_for_both_spouses(g: HouseholdGraph) -> None:
    a, b = _people(g, 2)
    ia, ib = g.file_jointly(a, b, 2026, SELF, START)
    _commit(g)
    assert ia.joint_filer_person_id == b and ib.joint_filer_person_id == a
    for p in (a, b):
        intent = g.filing_intent(p, 2026, MID)
        assert intent is not None
        assert intent.filing_status is FilingStatus.MARRIED_FILING_JOINTLY


def test_filing_intent_input_errors(g: HouseholdGraph) -> None:
    a, b = _people(g, 2)
    mfj = FilingStatus.MARRIED_FILING_JOINTLY
    with pytest.raises(GraphError, match="exactly when filing jointly"):
        g.record_filing_intent(a, 2026, mfj, SELF, START)
    with pytest.raises(GraphError, match="exactly when filing jointly"):
        g.record_filing_intent(a, 2026, FilingStatus.SINGLE, SELF, START, joint_filer_id=b)
    with pytest.raises(GraphError, match="with themselves"):
        g.record_filing_intent(a, 2026, mfj, SELF, START, joint_filer_id=a)


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"expects_to_file": True, "filing_status": None}, "status_iff_filing"),
        ({"expects_to_file": False, "filing_status": FilingStatus.SINGLE}, "status_iff_filing"),
        (
            {"expects_to_file": True, "filing_status": FilingStatus.MARRIED_FILING_JOINTLY},
            "joint_filer_iff_joint",
        ),
        ({"tax_year": 1999}, "tax_year_range"),
    ],
)
def test_database_enforces_filing_intent_consistency(
    g: HouseholdGraph, values: dict[str, object], constraint: str
) -> None:
    (p,) = _people(g, 1)
    row: dict[str, object] = {
        "person_id": p,
        "tax_year": 2026,
        "expects_to_file": True,
        "filing_status": FilingStatus.SINGLE,
        "joint_filer_person_id": None,
    }
    row.update(values)
    with pytest.raises(IntegrityError, match=constraint):
        g.filing_intents.record(SELF, START, **row)
    g.session.rollback()


def test_database_rejects_joint_filing_with_self(g: HouseholdGraph) -> None:
    (p,) = _people(g, 1)
    with pytest.raises(IntegrityError, match="joint_filer_not_self"):
        g.filing_intents.record(
            SELF,
            START,
            person_id=p,
            tax_year=2026,
            expects_to_file=True,
            filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
            joint_filer_person_id=p,
        )
    g.session.rollback()


def test_dependent_claims(g: HouseholdGraph) -> None:
    mom, dad, kid, nephew = _people(g, 4)
    claim = g.claim_dependent(mom, kid, 2026, SELF, START, claimed_on_last_return=True)
    g.claim_dependent(mom, nephew, 2026, SELF, START, expected=False)
    _commit(g)
    assert claim.expected is True and claim.claimed_on_last_return is True
    assert g.dependents_of(mom, 2026, MID) == {kid, nephew}
    assert g.dependents_of(mom, 2025, MID) == set()
    assert g.claimant_of(kid, 2026, MID) == mom
    assert g.claimant_of(kid, 2025, MID) is None
    assert g.claimant_of(mom, 2026, MID) is None
    # Only one taxpayer may claim a dependent for a year.
    _conflict_then_rollback(
        g,
        lambda: g.claim_dependent(dad, kid, 2026, SELF, MID),
        "already claimed by another taxpayer",
    )
    g.claim_dependent(dad, kid, 2027, SELF, START)  # a different year is fine
    _commit(g)
    assert g.claimant_of(kid, 2027, MID) == dad
    with pytest.raises(GraphError, match="claim themselves"):
        g.claim_dependent(kid, kid, 2026, SELF, START)
    with pytest.raises(IntegrityError, match="ck_tax_dependent_claim_not_self"):
        g.dependent_claims.record(
            SELF,
            START,
            claimant_person_id=kid,
            dependent_person_id=kid,
            tax_year=2028,
            expected=True,
            claimed_on_last_return=False,
        )
    g.session.rollback()


def test_unrecognized_integrity_errors_propagate(g: HouseholdGraph) -> None:
    (p,) = _people(g, 1)
    ghost = uuid.uuid4()
    for call in (
        lambda: g.set_residence(p, ghost, HOME, PRIVATE, SELF, START),
        lambda: g.join_living_group(ghost, p, SELF, START),
        lambda: g.join_meal_group(ghost, p, SELF, START),
        lambda: g.set_parental_control(p, ghost, SELF, START),
        lambda: g.record_filing_intent(ghost, 2026, None, SELF, START),
        lambda: g.claim_dependent(p, ghost, 2026, SELF, START),
    ):
        with pytest.raises(IntegrityError) as exc:
            call()
        assert not isinstance(exc.value, GraphConflictError)
        assert "foreign key" in str(exc.value.orig)
        g.session.rollback()
