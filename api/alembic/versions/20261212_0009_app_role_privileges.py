"""Least-privilege database role for the API.

Creates the NOLOGIN group role ``rie_app`` (roles are cluster-wide, so it is created only if
missing and never dropped), grants it exactly ``app.db.privileges.TABLE_PRIVILEGES``, and makes
audit partition creation a ``SECURITY DEFINER`` function so the API needs no DDL rights. The
API's login role is created by ``python -m app.db.roles``.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

from alembic import op
from app.db.privileges import (
    APP_APPEND,
    APP_ROLE,
    AUDIT_PARTITION_FUNCTION,
    CREATE_APP_ROLE,
    EVIDENCE,
    READ_ONLY,
    TableGrant,
    grant_ddl,
    revoke_ddl,
)

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here: later tables get their grants in their own migrations.
EVIDENCE_TABLES = (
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
    "parental_control",
    "person_demographic",
    "person_fact",
    "person_identifier",
    "person_name",
    "relationship",
    "residence",
    "resource_ownership",
    "resource_valuation",
    "tax_dependent_claim",
    "tax_filing_intent",
)
GRANTS: dict[str, TableGrant] = {
    **dict.fromkeys(EVIDENCE_TABLES, EVIDENCE),
    **dict.fromkeys(
        ("address", "audit_event", "living_group", "meal_group", "resource"), APP_APPEND
    ),
    "person": TableGrant(insert=True, update_columns=("status", "merged_into_person_id")),
    "identity_link": TableGrant(insert=True, update_columns=("unlinked_at", "unlink_reason")),
    "fact_type": READ_ONLY,
}
SEQUENCES = ("audit_event_seq",)


def upgrade() -> None:
    op.execute(CREATE_APP_ROLE)
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    for table, spec in GRANTS.items():
        for stmt in grant_ddl(table, spec):
            op.execute(stmt)
    for seq in SEQUENCES:
        op.execute(f"GRANT USAGE ON SEQUENCE {seq} TO {APP_ROLE}")
    op.execute(
        f"ALTER FUNCTION {AUDIT_PARTITION_FUNCTION} SECURITY DEFINER SET search_path = public, pg_temp"
    )
    op.execute(f"REVOKE EXECUTE ON FUNCTION {AUDIT_PARTITION_FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {AUDIT_PARTITION_FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE EXECUTE ON FUNCTION {AUDIT_PARTITION_FUNCTION} FROM {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON FUNCTION {AUDIT_PARTITION_FUNCTION} TO PUBLIC")
    op.execute(f"ALTER FUNCTION {AUDIT_PARTITION_FUNCTION} SECURITY INVOKER RESET search_path")
    for seq in SEQUENCES:
        op.execute(f"REVOKE USAGE ON SEQUENCE {seq} FROM {APP_ROLE}")
    for table in GRANTS:
        op.execute(revoke_ddl(table))
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
