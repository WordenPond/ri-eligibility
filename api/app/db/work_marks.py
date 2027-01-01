"""Which tables the work queue has to hear about (ADR 0013): docs/architecture/work-queue.md.

A trigger on each table in ``MARKS`` adds a row to ``work_mark`` in the same transaction as the
change: whose record, or which application, has to be looked at again. A table that is not in
``MARKS`` is in ``NOT_MARKED`` with the reason; a test fails for a table in neither, and for a live
trigger that differs from this list.

Each subject is written ``kind:column``. The first two name the subject themselves. The others are
looked up when the row is written:

- ``person``: that person;
- ``application``: that application;
- ``determination``: the application it decided, or its person when it has none;
- ``hearing``: the application whose decision is appealed;
- ``resource``: everyone who owns it, or ever did.

An empty column marks nothing. A new table's migration runs ``mark_ddl(table, *subjects)``.
"""

MARK_FUNCTION = "rie_mark_work()"

_PERSON = ("person:person_id",)
_APPLICATION = ("application:application_id",)

MARKS: dict[str, tuple[str, ...]] = {
    # Evidence about a person.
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
        ],
        _PERSON,
    ),
    "relationship": ("person:from_person_id", "person:to_person_id"),
    "parental_control": ("person:child_person_id", "person:controlling_person_id"),
    "tax_dependent_claim": ("person:claimant_person_id", "person:dependent_person_id"),
    "resource_valuation": ("resource:resource_id",),
    # A merge: the record, and the one it is merged into or was.
    "person": ("person:id", "person:merged_into_person_id"),
    # What is filed, decided, granted and told.
    "application": ("application:id",),
    "application_person": _APPLICATION,
    "snap_joined": _APPLICATION,
    "application_case": _APPLICATION,
    "eligibility_case": ("person:case_head_person_id",),
    "determination": ("application:application_id", "person:person_id"),
    "eligibility_segment": _PERSON,
    "notice_delivery": ("determination:determination_id",),
    "restoration": _APPLICATION,
    # Fair hearings: their queue comes with #386.
    "hearing_request": _APPLICATION,
    "hearing_schedule": ("hearing:hearing_request_id",),
    "hearing_decision": ("hearing:hearing_request_id",),
    "hearing_decision_text": ("hearing:hearing_request_id",),
    "hearing_reopening": ("hearing:hearing_request_id",),
    "hearing_notice": ("hearing:hearing_request_id",),
}

_ANCHOR = "only an anchor: what is said of it is evidence, which marks"
_SENT = "what was sent to another agency or a plan: no queue lists it"
_ACCESS = "who may sign in or see a record, not what waits"
_FIGURES = "figures and codes change with a deployment, after which the queue is rebuilt"
_DRAFT = "nobody's application yet: the list of unfinished ones is read as it is"
_FTI = "federal tax information: the queue never reads it nor says that it changed"

NOT_MARKED: dict[str, str] = {
    "address": _ANCHOR,
    "living_group": _ANCHOR,
    "meal_group": _ANCHOR,
    "resource": _ANCHOR,
    "identity_link": "which outside record is whose: a merge marks the people themselves",
    "application_filing": "each application it opened marks itself",
    "application_signature": "how it was signed, in the transaction that files the application",
    "application_draft": _DRAFT,
    "own_application_draft": _DRAFT,
    "account_link": _ACCESS,
    "app_user": _ACCESS,
    "organization": _ACCESS,
    "organization_membership": _ACCESS,
    "staff_member": _ACCESS,
    "msis_case": _SENT,
    "msis_id": _SENT,
    "managed_care_plan": _SENT,
    "x12_interchange": _SENT,
    "x12_834_member": _SENT,
    "fact_type": _FIGURES,
    "parameter_load": _FIGURES,
    "parameter_value": _FIGURES,
    "audit_event": "what was done: the change itself marks",
    "fti.fti_income": _FTI,
    "fti.fti_determination": "its determination marks",
    "work_mark": "the queue's own",
    "work_item": "the queue's own",
    "report_run": "no queue reads it",
}


def trigger_name(table: str) -> str:
    return f"tr_{table}_marks_work"


def mark_ddl(table: str, *subjects: str) -> str:
    """The trigger that marks ``subjects`` for each row written to ``table``."""
    said = ", ".join(f"'{subject}'" for subject in subjects)
    return (
        f"CREATE TRIGGER {trigger_name(table)} AFTER INSERT OR UPDATE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {MARK_FUNCTION.removesuffix('()')}({said})"
    )


def unmark_ddl(table: str) -> str:
    return f"DROP TRIGGER {trigger_name(table)} ON {table}"
