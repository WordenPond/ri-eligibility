"""The work queue's index, and the marks that keep it right (ADR 0013):
docs/architecture/work-queue.md.

``work_item`` holds what may be waiting for a worker: ids and dates, never why. ``work_mark`` holds
whose records changed. A trigger on every table the queues read adds a mark in the transaction that
makes the change, so a change is never saved without one. Nothing reads or fills ``work_item`` yet.

``rie_mark_work`` runs with its owner's rights: an applicant's own request has to leave a mark too,
and may not see all that says whose it is. It returns nothing, and only the triggers call it.

Revision ID: 0043
Revises: 0042
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, READ_ONLY, grant_ddl, revoke_ddl
from app.db.work_marks import mark_ddl, unmark_ddl

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ITEM = "work_item"
MARK = "work_mark"
POLICY = "rie_context"
STAFF = "rie_has_context() AND rie_scope('all')"
OPEN = sa.text("closed_at IS NULL")

_PERSON = ("person:person_id",)
_APPLICATION = ("application:application_id",)
# app.db.work_marks.MARKS as it was: a later change to it never rewrites this.
MARKS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(
        [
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
            "eligibility_segment",
        ],
        _PERSON,
    ),
    "relationship": ("person:from_person_id", "person:to_person_id"),
    "parental_control": ("person:child_person_id", "person:controlling_person_id"),
    "tax_dependent_claim": ("person:claimant_person_id", "person:dependent_person_id"),
    "resource_valuation": ("resource:resource_id",),
    "person": ("person:id", "person:merged_into_person_id"),
    "application": ("application:id",),
    "application_person": _APPLICATION,
    "snap_joined": _APPLICATION,
    "application_case": _APPLICATION,
    "eligibility_case": ("person:case_head_person_id",),
    "determination": ("application:application_id", "person:person_id"),
    "notice_delivery": ("determination:determination_id",),
    "restoration": _APPLICATION,
    "hearing_request": _APPLICATION,
    "hearing_schedule": ("hearing:hearing_request_id",),
    "hearing_decision": ("hearing:hearing_request_id",),
    "hearing_decision_text": ("hearing:hearing_request_id",),
    "hearing_reopening": ("hearing:hearing_request_id",),
    "hearing_notice": ("hearing:hearing_request_id",),
}

MARK_WORK = """
CREATE FUNCTION rie_mark_work() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  this_xid CONSTANT bigint := pg_current_xact_id()::text::bigint;
  subject text;
  named uuid;
  ids uuid[];
BEGIN
  FOREACH subject IN ARRAY TG_ARGV LOOP
    -- Only the one column: a determination's row also holds its whole input and trace.
    EXECUTE format('SELECT $1.%I', split_part(subject, ':', 2)) INTO named USING NEW;
    ids := ARRAY[named];
    IF TG_OP = 'UPDATE' THEN  -- undoing a merge: whom it was merged into is only in the old row
      EXECUTE format('SELECT $1.%I', split_part(subject, ':', 2)) INTO named USING OLD;
      ids := ids || named;
    END IF;

    CASE split_part(subject, ':', 1)
      WHEN 'person' THEN
        INSERT INTO work_mark (person_id, xid)
        SELECT DISTINCT i, this_xid FROM unnest(ids) i WHERE i IS NOT NULL
        ON CONFLICT DO NOTHING;
      WHEN 'application' THEN
        INSERT INTO work_mark (application_id, xid)
        SELECT DISTINCT i, this_xid FROM unnest(ids) i WHERE i IS NOT NULL
        ON CONFLICT DO NOTHING;
      WHEN 'determination' THEN
        INSERT INTO work_mark (application_id, person_id, xid)
        SELECT DISTINCT d.application_id,
               CASE WHEN d.application_id IS NULL THEN d.person_id END, this_xid
        FROM determination d WHERE d.id = ANY (ids)
        ON CONFLICT DO NOTHING;
      WHEN 'hearing' THEN
        INSERT INTO work_mark (application_id, xid)
        SELECT DISTINCT h.application_id, this_xid FROM hearing_request h WHERE h.id = ANY (ids)
        ON CONFLICT DO NOTHING;
      WHEN 'resource' THEN
        INSERT INTO work_mark (person_id, xid)
        SELECT DISTINCT o.person_id, this_xid FROM resource_ownership o
        WHERE o.resource_id = ANY (ids)
        ON CONFLICT DO NOTHING;
    END CASE;  -- anything else is an error: never a change without its mark
  END LOOP;
  RETURN NULL;
END;
$$
"""


def _id(name: str, target: str | None = None, *, nullable: bool = True) -> sa.Column[object]:
    fk = [sa.ForeignKey(f"{target}.id", name=f"fk_{ITEM}_{name}_{target}")] if target else []
    return sa.Column(name, pg.UUID(as_uuid=True), *fk, nullable=nullable)


def _time(name: str, *, now: bool = False, nullable: bool = False) -> sa.Column[object]:
    default = sa.func.now() if now else None
    return sa.Column(name, sa.DateTime(timezone=True), server_default=default, nullable=nullable)


def upgrade() -> None:
    op.create_table(
        ITEM,
        _id("id", nullable=False),
        sa.Column("queue", sa.String(20), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("kind", sa.String(10), nullable=True),
        _id("applicant_person_id", "person", nullable=False),
        _id("person_id", "person", nullable=False),
        _id("application_id", "application"),
        _id("determination_id", "determination"),
        _id("case_id", "eligibility_case"),
        _id("hearing_request_id", "hearing_request"),
        sa.Column("month", sa.Date(), nullable=True),
        _time("sort_at"),
        sa.Column("show_from", sa.Date(), nullable=True),
        sa.Column("show_until", sa.Date(), nullable=True),
        _time("opened_at", now=True),
        _time("closed_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_work_item"),
        sa.CheckConstraint(
            """CASE queue
  WHEN 'to_decide' THEN application_id IS NOT NULL
  WHEN 'notice' THEN application_id IS NOT NULL AND determination_id IS NOT NULL
  WHEN 'change' THEN application_id IS NOT NULL AND determination_id IS NOT NULL
  WHEN 'renewal' THEN case_id IS NOT NULL
  WHEN 'restoration' THEN application_id IS NOT NULL AND month IS NOT NULL
  WHEN 'reminder' THEN application_id IS NOT NULL AND case_id IS NOT NULL
  WHEN 'hearing' THEN application_id IS NOT NULL AND hearing_request_id IS NOT NULL
  ELSE false END""",
            name="ck_work_item_names_its_subject",
        ),
        sa.CheckConstraint("closed_at >= opened_at", name="ck_work_item_closed_after_opened"),
        sa.CheckConstraint("show_until >= show_from", name="ck_work_item_shown_in_order"),
    )
    op.create_index(
        "uq_work_item_open",
        ITEM,
        [
            "queue",
            "application_id",
            "determination_id",
            "case_id",
            "hearing_request_id",
            "month",
        ],
        unique=True,
        postgresql_where=OPEN,
        postgresql_nulls_not_distinct=True,
    )
    for name, columns in (
        ("ix_work_item_open_queue", ["queue", "sort_at", "id"]),
        ("ix_work_item_open_applicant", ["applicant_person_id"]),
        ("ix_work_item_open_application", ["application_id"]),
        ("ix_work_item_open_person", ["person_id"]),
    ):
        op.create_index(name, ITEM, columns, postgresql_where=OPEN)

    op.create_table(
        MARK,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        _id("person_id"),
        _id("application_id"),
        sa.Column("xid", sa.BigInteger(), nullable=False),
        _time("marked_at", now=True),
        _time("done_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_work_mark"),
        sa.CheckConstraint(
            "num_nonnulls(person_id, application_id) = 1", name="ck_work_mark_one_subject"
        ),
    )
    op.create_index(
        "uq_work_mark_subject",
        MARK,
        ["xid", "marked_at", "person_id", "application_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_index(
        "ix_work_mark_waiting", MARK, ["id"], postgresql_where=sa.text("done_at IS NULL")
    )

    # Staff and the system only: what waits says that someone applied, or was decided.
    for table in (ITEM, MARK):
        for statement in grant_ddl(table, READ_ONLY):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} USING ({STAFF}) WITH CHECK ({STAFF})"
        )

    op.execute(MARK_WORK)
    op.execute("REVOKE EXECUTE ON FUNCTION rie_mark_work() FROM PUBLIC")
    for table, subjects in MARKS.items():
        op.execute(mark_ddl(table, *subjects))


def downgrade() -> None:
    for table in MARKS:
        op.execute(unmark_ddl(table))
    op.execute("DROP FUNCTION rie_mark_work()")
    for table in (MARK, ITEM):
        op.execute(f"DROP POLICY {POLICY} ON {table}")
        op.execute(revoke_ddl(table))
        op.drop_table(table)
