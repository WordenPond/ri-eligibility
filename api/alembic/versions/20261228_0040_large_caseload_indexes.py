"""Indexes that keep a page as quick with 300,000 applications as with a few.

Measured with ``make load-test`` (docs/architecture/load-test.md). Without them these read a whole
table each time: a page of applications (by program, newest or oldest first), the records merged
into a person's, and the decisions with facts about someone other than who applied.

The last is an array, and as in migration 0021 the API's role can't use an index on it under
row-level security, because the array operators aren't leakproof. ``rie_determinations_naming``
runs with its owner's rights and returns only ids, and none for someone the caller can't see
(#20). Reading the decisions themselves is still up to the table's own policy.

Revision ID: 0040
Revises: 0039
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.db.privileges import APP_ROLE

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTION = "rie_determinations_naming(uuid)"
NAMING = """
CREATE FUNCTION rie_determinations_naming(pid uuid) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp ROWS 10 AS $$
  SELECT id FROM determination
  WHERE rie_has_context() AND rie_sees_person(pid) AND other_person_ids @> ARRAY[pid]
$$
"""


def upgrade() -> None:
    op.create_index(
        "ix_application_program_date",
        "application",
        ["program", sa.text("application_date DESC"), "id"],
    )
    op.create_index("ix_person_merged_into_person_id", "person", ["merged_into_person_id"])
    op.create_index(
        "ix_determination_other_person_ids",
        "determination",
        ["other_person_ids"],
        postgresql_using="gin",
    )
    op.execute(NAMING)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.drop_index("ix_determination_other_person_ids", table_name="determination")
    op.drop_index("ix_person_merged_into_person_id", table_name="person")
    op.drop_index("ix_application_program_date", table_name="application")
