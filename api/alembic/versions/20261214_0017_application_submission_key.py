"""Make a retried SNAP submission safe with an idempotency key (#127).

The client sends the same random key on every attempt at one draft. A unique index lets the
database keep two attempts from both being recorded; ``content_hash`` lets the API tell a plain
retry (same content) from the same key reused for different content. Both columns are nullable, so
rows filed before this migration, and any caller that sends no key, are unaffected (NULLs are
distinct in a unique index).

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "uq_application_submission_key"


def upgrade() -> None:
    op.add_column("application", sa.Column("submission_key", pg.UUID(as_uuid=True), nullable=True))
    op.add_column("application", sa.Column("content_hash", sa.String(64), nullable=True))
    op.create_unique_constraint(CONSTRAINT, "application", ["submission_key"])


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT, "application", type_="unique")
    op.drop_column("application", "content_hash")
    op.drop_column("application", "submission_key")
