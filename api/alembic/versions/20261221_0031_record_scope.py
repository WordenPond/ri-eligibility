"""Whose records each user may see (#20): docs/architecture/record-scope.md.

Every row that is about a person is visible, and writable, only when that person is in the
signed-in user's scope. The scope is a transaction-local setting, ``rie.scope``, beside
``rie.actor`` (``app.db.context``): a comma-separated set of tokens.

- ``all``: every record (staff, auditors, and this system's own jobs).
- ``filed``: the people on the applications this user filed, and the records this user created
  (assisters).
- none: nothing about anyone (policy administrators; applicants until their accounts are linked).

``rie_sees_person(person)`` decides it, with its owner's rights so its own lookups aren't scoped.
Each table's ``rie_context`` policy calls it on the person the row is about; rows that name no
person directly (an address, a resource, a living or meal group) are visible through the people
they belong to, or to whoever created them. ``person``, ``address``, ``resource``,
``living_group`` and ``meal_group`` gain ``created_by``, filled in by the database from
``rie.actor``, so what a user has just written is visible to them before it is linked to anyone.

Three things that must see past the caller's scope run with their owner's rights: the audit
chain trigger (each event is chained to the last one written, whoever's it is),
``rie_identifier_taken`` (an identifier stays its one owner's, whoever asks) and
``rie_address_id`` (an address is shared: one on record is found by its key, and only its id is
learned).

Revision ID: 0031
Revises: 0030
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.db.privileges import APP_ROLE

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY = "rie_context"
FTI_POLICY = "rie_fti"
OWNED = ("person", "address", "resource", "living_group", "meal_group")
CREATED_BY_DEFAULT = "coalesce(nullif(current_setting('rie.actor', true), ''), 'unknown')"

_DEFINER = "LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp"
FUNCTIONS = """
CREATE FUNCTION rie_actor() RETURNS text
LANGUAGE sql STABLE AS $$
  SELECT coalesce(current_setting('rie.actor', true), '')
$$;
CREATE FUNCTION rie_scope(token text) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT public.rie_has_context()
     AND token = ANY (string_to_array(coalesce(current_setting('rie.scope', true), ''), ','))
$$;
CREATE FUNCTION rie_draft_key() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT CAST(nullif(current_setting('rie.draft_key', true), '') AS uuid)
$$;
CREATE FUNCTION rie_sees_person(pid uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_scope('all') OR (rie_scope('filed') AND (
    EXISTS (SELECT 1 FROM person p WHERE p.id = pid AND p.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM application_person ap JOIN application a ON a.id = ap.application_id
               WHERE ap.person_id = pid AND a.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM snap_joined j JOIN application a ON a.id = j.application_id
               WHERE j.person_id = pid AND a.created_by = rie_actor())
  ))
$$;
CREATE FUNCTION rie_sees_address(aid uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_scope('all')
    OR EXISTS (SELECT 1 FROM address x WHERE x.id = aid AND x.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM residence r WHERE r.address_id = aid AND rie_sees_person(r.person_id))
    OR EXISTS (SELECT 1 FROM expense e WHERE e.address_id = aid AND rie_sees_person(e.person_id))
$$;
CREATE FUNCTION rie_sees_resource(rid uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_scope('all')
    OR EXISTS (SELECT 1 FROM resource x WHERE x.id = rid AND x.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM resource_ownership o
               WHERE o.resource_id = rid AND rie_sees_person(o.person_id))
$$;
CREATE FUNCTION rie_sees_living_group(gid uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_scope('all')
    OR EXISTS (SELECT 1 FROM living_group x WHERE x.id = gid AND x.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM living_group_member m
               WHERE m.living_group_id = gid AND rie_sees_person(m.person_id))
$$;
CREATE FUNCTION rie_sees_meal_group(gid uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_scope('all')
    OR EXISTS (SELECT 1 FROM meal_group x WHERE x.id = gid AND x.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM meal_group_member m
               WHERE m.meal_group_id = gid AND rie_sees_person(m.person_id))
$$;
CREATE FUNCTION rie_sees_determination(did uuid) RETURNS boolean
{_DEFINER} AS $$
  SELECT EXISTS (SELECT 1 FROM determination d WHERE d.id = did AND rie_sees_person(d.person_id))
$$;
CREATE FUNCTION rie_address_id(key text) RETURNS uuid
{_DEFINER} AS $$
  SELECT a.id FROM address a WHERE rie_has_context() AND a.normalized_key = key
$$;
CREATE FUNCTION rie_identifier_taken(kind text, blind text, on_day date) RETURNS boolean
{_DEFINER} AS $$
  SELECT rie_has_context() AND EXISTS (
    SELECT 1 FROM person_identifier i
    WHERE i.id_type = kind AND i.value_blind_index = blind
      AND upper_inf(i.recorded_period) AND i.valid_period @> on_day
  )
$$;
""".replace("{_DEFINER}", _DEFINER)
FUNCTION_NAMES = (
    "rie_address_id(text)",
    "rie_identifier_taken(text, text, date)",
    "rie_sees_determination(uuid)",
    "rie_sees_meal_group(uuid)",
    "rie_sees_living_group(uuid)",
    "rie_sees_resource(uuid)",
    "rie_sees_address(uuid)",
    "rie_sees_person(uuid)",
    "rie_scope(text)",
    "rie_draft_key()",
    "rie_actor()",
)


def _person(column: str = "person_id") -> str:
    return f"rie_sees_person({column})"


def _either(a: str, b: str) -> str:
    return f"rie_sees_person({a}) OR rie_sees_person({b})"


def _owned(kind: str) -> str:
    return f"created_by = rie_actor() OR rie_sees_{kind}(id)"


# Frozen here: a later table states its own expression in its migration.
SCOPED: dict[str, str] = {
    **{
        table: _person()
        for table in (
            "disability",
            "employment",
            "expense",
            "immigration_status",
            "income",
            "institutional_stay",
            "living_group_member",
            "meal_group_member",
            "medicare_entitlement",
            "other_coverage",
            "person_demographic",
            "person_fact",
            "person_identifier",
            "person_name",
            "residence",
            "resource_ownership",
            "tax_filing_intent",
            "identity_link",
            "application_person",
            "snap_joined",
            "application_case",
            "determination",
            "eligibility_segment",
            "notice_delivery",
            "restoration",
        )
    },
    "relationship": _either("from_person_id", "to_person_id"),
    "parental_control": _either("child_person_id", "controlling_person_id"),
    "tax_dependent_claim": _either("claimant_person_id", "dependent_person_id"),
    "resource_valuation": "rie_sees_resource(resource_id)",
    "eligibility_case": _person("case_head_person_id"),
    "person": "created_by = rie_actor() OR rie_sees_person(id)",
    "address": _owned("address"),
    "resource": _owned("resource"),
    "living_group": _owned("living_group"),
    "meal_group": _owned("meal_group"),
    "application": "created_by = rie_actor() OR rie_sees_person(applicant_person_id)",
    "application_filing": "created_by = rie_actor() OR rie_sees_person(applicant_person_id)",
    # Staff share drafts; an assister sees those they saved, and one whose key they hold.
    "application_draft": (
        "created_by = rie_actor() OR saved_by = rie_actor() OR submission_key = rie_draft_key()"
    ),
    # Anyone may write their own audit events; reading them is scoped.
    "audit_event": "actor_id = rie_actor()",
}
FTI_SCOPED = {
    "fti.fti_income": "rie_fti_allowed() AND (rie_scope('all') OR rie_sees_person(person_id))",
    "fti.fti_determination": (
        "rie_fti_allowed() AND (rie_scope('all') OR rie_sees_determination(determination_id))"
    ),
}

CHAIN_FUNCTION = "rie_audit_chain()"
HISTORY = """
CREATE OR REPLACE FUNCTION rie_access_history(subject uuid) RETURNS SETOF audit_event
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT * FROM audit_event
  WHERE rie_has_context() AND {scope}subject_person_ids @> ARRAY[subject]
$$
"""


def _set(table: str, using: str, check: str) -> None:
    op.execute(f"ALTER POLICY {POLICY} ON {table} USING ({using}) WITH CHECK ({check})")


def upgrade() -> None:
    for table in OWNED:
        op.add_column(
            table,
            sa.Column(
                "created_by",
                sa.String(200),
                nullable=True,
                server_default=sa.text(CREATED_BY_DEFAULT),
            ),
        )
    # Who created each existing person: the actor of the audit event that recorded it.
    op.execute(
        "UPDATE person p SET created_by = e.actor_id FROM audit_event e "
        "WHERE e.action = 'create' AND e.resource_type = 'person' AND p.id = ANY (e.resource_ids)"
    )
    for table in OWNED:
        op.execute(f"UPDATE {table} SET created_by = 'unknown' WHERE created_by IS NULL")  # noqa: S608
        op.alter_column(table, "created_by", nullable=False)
    op.execute("CREATE INDEX ix_application_created_by ON application (created_by)")
    op.execute("CREATE INDEX ix_person_created_by ON person (created_by)")

    op.execute(FUNCTIONS)
    for name in FUNCTION_NAMES:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {name} TO {APP_ROLE}")
    # Chained to the last event written, whoever's: never only to the ones the caller may read.
    op.execute(
        f"ALTER FUNCTION {CHAIN_FUNCTION} SECURITY DEFINER SET search_path = public, pg_temp"
    )
    op.execute(HISTORY.format(scope="rie_sees_person(subject) AND "))

    for table, expression in SCOPED.items():
        # ``rie_scope('all')`` first, inline: staff never pay for a call per row (a function
        # with its owner's rights is never inlined).
        scoped = f"rie_has_context() AND (rie_scope('all') OR {expression})"
        check = "rie_has_context()" if table == "audit_event" else scoped
        _set(table, scoped, check)
    for table, expression in FTI_SCOPED.items():
        op.execute(
            f"ALTER POLICY {FTI_POLICY} ON {table} USING ({expression}) WITH CHECK ({expression})"
        )


def downgrade() -> None:
    for table in FTI_SCOPED:
        op.execute(
            f"ALTER POLICY {FTI_POLICY} ON {table} USING (public.rie_fti_allowed()) "
            "WITH CHECK (public.rie_fti_allowed())"
        )
    for table in SCOPED:
        _set(table, "rie_has_context()", "rie_has_context()")
    op.execute(HISTORY.format(scope=""))
    op.execute(f"ALTER FUNCTION {CHAIN_FUNCTION} SECURITY INVOKER RESET search_path")
    for name in FUNCTION_NAMES:
        op.execute(f"DROP FUNCTION {name}")
    op.execute("DROP INDEX ix_person_created_by")
    op.execute("DROP INDEX ix_application_created_by")
    for table in OWNED:
        op.drop_column(table, "created_by")
