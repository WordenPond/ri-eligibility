"""What the API's database role may do, table by table (least privilege, AC-6).

Migrations and deploy steps run as the schema owner (``MIGRATION_DATABASE_URL``). The API runs
as a login role that is a member of ``APP_ROLE`` (``DATABASE_URL``) and gets only what is listed
here:

- No DELETE or TRUNCATE anywhere. The evidence purge flag (``rie.allow_purge``) is therefore
  usable only by the owner, never by the API.
- No DDL. Audit partitions are created through one ``SECURITY DEFINER`` function.
- UPDATE only on the columns the code legitimately changes. For evidence that is
  ``recorded_period``, and the bitemporal guard trigger further limits it to closing an open
  period.
- Not the owner of anything, so row-level security policies apply to it.

Every table must appear in ``TABLE_PRIVILEGES``; a test fails for a table that does not, and it
checks the live grants match this spec. A new table's migration calls
``grant_ddl(table, <its TableGrant>)`` and the table is added here.
"""

from dataclasses import dataclass

APP_ROLE = "rie_app"
AUDIT_PARTITION_FUNCTION = "rie_audit_ensure_partition(date)"


@dataclass(frozen=True)
class TableGrant:
    select: bool = True
    insert: bool = False
    update_columns: tuple[str, ...] = ()


READ_ONLY = TableGrant()
APP_APPEND = TableGrant(insert=True)
EVIDENCE = TableGrant(insert=True, update_columns=("recorded_period",))

TABLE_PRIVILEGES: dict[str, TableGrant] = {
    # Bitemporal evidence: append, and close recorded_period on supersession.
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
        ],
        EVIDENCE,
    ),
    # Insert-only records and anchors.
    "address": APP_APPEND,
    "application": APP_APPEND,
    "application_person": APP_APPEND,
    # One filing that opened applications for several programs (#42): insert-only.
    "application_filing": APP_APPEND,
    # An application saved to finish later (#42): saved again, then closed and erased.
    "application_draft": TableGrant(
        insert=True,
        update_columns=(
            "application_date",
            "content_ciphertext",
            "names_ciphertext",
            "content_digest",
            "version",
            "saved_by",
            "saved_at",
            "closed_at",
            "closed_as",
            "closed_by",
        ),
    ),
    # How an applicant signed what they filed online (#20, #42): insert-only.
    "application_signature": APP_APPEND,
    # What an applicant saved to finish later, seen only by them: saved again, then erased.
    "own_application_draft": TableGrant(
        insert=True,
        update_columns=(
            "content_ciphertext",
            "content_digest",
            "version",
            "saved_at",
            "closed_at",
            "closed_as",
        ),
    ),
    # Organizations and their members (#20): sign-ins recorded, ends and deactivations final.
    "app_user": TableGrant(insert=True, update_columns=("username", "last_seen_at")),
    "organization": TableGrant(
        insert=True, update_columns=("name", "deactivated_at", "deactivated_by")
    ),
    "organization_membership": TableGrant(insert=True, update_columns=("ended_at", "ended_by")),
    # Which case a filing continues, one row per person (#45, ADR 0008): insert-only.
    "application_case": APP_APPEND,
    # A sign-in linked to a person (#20): issued, then ended; claimed only through
    # rie_link_account(), with the owner's rights.
    "account_link": TableGrant(insert=True, update_columns=("ended_at", "ended_by")),
    # Who the staff are (ADR 0011): kept up to date at sign-in, never deleted.
    "msis_case": APP_APPEND,
    "msis_id": APP_APPEND,
    # Managed care plans, kept by policy administrators; the 834 files sent to them, and what
    # each told a plan about each person, insert-only (#51).
    "managed_care_plan": TableGrant(
        insert=True, update_columns=("name", "fein", "trading_partner_id", "updated_at")
    ),
    "x12_interchange": APP_APPEND,
    "x12_834_member": APP_APPEND,
    "staff_member": TableGrant(insert=True, update_columns=("username", "roles", "last_seen_at")),
    "snap_joined": APP_APPEND,
    "audit_event": APP_APPEND,
    "living_group": APP_APPEND,
    "meal_group": APP_APPEND,
    "resource": APP_APPEND,
    # Merge and unmerge change a person's status; unlinking closes an identity link.
    "person": TableGrant(insert=True, update_columns=("status", "merged_into_person_id")),
    "identity_link": TableGrant(insert=True, update_columns=("unlinked_at", "unlink_reason")),
    # Registered at deploy time by the owner (python -m app.facts sync); the API only reads.
    "fact_type": READ_ONLY,
    # Loaded by the owner (python -m app.params load); rules only read them.
    "parameter_load": READ_ONLY,
    "parameter_value": READ_ONLY,
    # Determinations are insert-only; segments close recorded_period when superseded.
    "determination": APP_APPEND,
    "eligibility_segment": EVIDENCE,
    # A record that a household was given a notice: insert-only.
    "notice_delivery": APP_APPEND,
    # Fair hearings and appeals (#47): all insert-only, like determination/notice_delivery.
    "hearing_request": APP_APPEND,
    "hearing_schedule": APP_APPEND,
    "hearing_decision": APP_APPEND,
    "hearing_decision_text": APP_APPEND,
    "hearing_reopening": APP_APPEND,
    "hearing_notice": APP_APPEND,
    # A record of whether a month's lost SNAP benefits are restored (#171): insert-only.
    "restoration": APP_APPEND,
    # Federal reports as they were run to be submitted (#334, ADR 0012): insert-only totals.
    "report_run": APP_APPEND,
    # Reports asked for and what the worker counted (#399): insert-only, about nobody.
    "report_request": APP_APPEND,
    "report_count": APP_APPEND,
    # Continuity across renewals (#45, ADR 0008): status and the renewal_due_date cache change.
    "eligibility_case": TableGrant(insert=True, update_columns=("status", "renewal_due_date")),
    # Federal tax information: same rights as evidence, but RLS also requires FTI access.
    "fti.fti_income": EVIDENCE,
    # The snapshot and trace of a determination that used FTI (#88): insert-only, like it.
    "fti.fti_determination": APP_APPEND,
    # What reports read of a determination (#399): written with it, insert-only, like it.
    "determination_report": APP_APPEND,
}

# Row-level security (migration 0010): every table above has exactly one policy for APP_ROLE.
CONTEXT_POLICY = "rie_context"  # rows only while a signed-in or system context is set
FTI_POLICY = "rie_fti"  # and, for the fti schema, only when that context may read FTI
FTI_TABLES = frozenset({"fti.fti_income", "fti.fti_determination"})

# Tables the API never touches.
OWNER_ONLY_TABLES = frozenset({"alembic_version"})

# Sequences the API's inserts advance (the audit chain trigger runs as the inserting role).
APP_SEQUENCES = (
    "audit_event_seq",
    "msis_number_seq",
    "msis_case_number_seq",
    "x12_control_number_seq",
)


def grant_ddl(table: str, spec: TableGrant) -> list[str]:
    """GRANT statements giving ``APP_ROLE`` exactly ``spec`` on ``table``."""
    out = [f"REVOKE ALL ON TABLE {table} FROM PUBLIC, {APP_ROLE}"]
    whole = [p for p, on in (("SELECT", spec.select), ("INSERT", spec.insert)) if on]
    if whole:
        out.append(f"GRANT {', '.join(whole)} ON TABLE {table} TO {APP_ROLE}")
    if spec.update_columns:
        out.append(
            f"GRANT UPDATE ({', '.join(spec.update_columns)}) ON TABLE {table} TO {APP_ROLE}"
        )
    return out


def revoke_ddl(table: str) -> str:
    return f"REVOKE ALL ON TABLE {table} FROM {APP_ROLE}"


# Built only from the APP_ROLE constant (no input), hence the noqa.
CREATE_APP_ROLE = f"""
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
    CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END $$
"""  # noqa: S608
