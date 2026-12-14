"""Let rental income carry its cost of doing business, not self-employment only (#148).

Rent counts after the cost of doing business (7 CFR 273.9(b)(1)(ii), 273.11(a); RICR §1.5.4(A)(2)),
so ``business_expenses`` is now allowed on ``rental`` income as well. Widening the check keeps every
existing row valid; the downgrade restores the narrower check.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "ck_income_business_expenses_only_self_employment"
NEW = "ck_income_business_expenses_income_types"
SELF_EMPLOYMENT_ONLY = (
    "business_expenses IS NULL OR (income_type = 'self_employment' AND business_expenses >= 0)"
)
SELF_EMPLOYMENT_OR_RENTAL = (
    "business_expenses IS NULL OR "
    "(income_type IN ('self_employment', 'rental') AND business_expenses >= 0)"
)


def upgrade() -> None:
    op.execute(f"ALTER TABLE income DROP CONSTRAINT {OLD}")
    op.execute(f"ALTER TABLE income ADD CONSTRAINT {NEW} CHECK ({SELF_EMPLOYMENT_OR_RENTAL})")


def downgrade() -> None:
    op.execute(f"ALTER TABLE income DROP CONSTRAINT {NEW}")
    op.execute(f"ALTER TABLE income ADD CONSTRAINT {OLD} CHECK ({SELF_EMPLOYMENT_ONLY})")
