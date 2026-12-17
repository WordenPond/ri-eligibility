"""The figures Medicare Savings Program and Part D Extra Help reason codes put in a Medicaid
notice (#44): docs/architecture/medicaid-notice.md.

``MedicaidNotice`` reads a determination's trace generically (``reason_paths``, ``path_scope`` in
``app.notices.medicaid``); this module turns what it finds into the placeholder details each of
MSP's and Extra Help's own reason codes' wording statements need. Keeping it apart from
``MedicaidNotice`` is what lets EAD and LTSS add their own dispatch module later, with their own
reason codes and figures, without touching the shared class or this one.

MSP's trace can hold more than one path to the same reason code at once: when a spouse at home is
deemed, the groups that deem (QI, QDWI) and the ones that don't (QMB, SLMB) can each fail
``MSP-INCOME-OVER`` or the shared ``ABD-RES-OVER`` on their own figures, and the determination
carries the reason code once however many groups failed on it. ``_chosen_path`` picks one path
deliberately, by ``PRIORITY``: a group that deems a spouse's income or resources first, because
its total is never less than a group that doesn't deem — never whichever path a flat search over
the whole trace happens to reach first (docs/architecture/medicaid-notice.md).
"""

from typing import Any

from app.notices.medicaid import DISPATCH, MedicaidNotice, path_scope, reason_paths
from app.notices.snap import money
from app.rules.programs.msp.application import msp_application
from app.rules.programs.msp.coverage import GROUPS, LABELS
from app.rules.programs.msp.lis import INCOME_OVER as LIS_INCOME_OVER
from app.rules.programs.msp.lis import NO_MEDICARE as LIS_NO_MEDICARE
from app.rules.programs.msp.lis import lis_full_subsidy

Scope = tuple[dict[str, Any], dict[str, Any]]
Path = list[dict[str, Any]]

# The order a group's own path is preferred when the same reason code failed on more than one
# group's path: a group that deems a spouse's income or resources first, then the rest in the
# order coverage.py pays for them.
PRIORITY = ("qi", "qdwi", "qmb", "slmb")
# The shared resource-over code (abd.countable_resources), which MSP and Extra Help denials can
# carry too (docs/architecture/abd.md).
RESOURCES_OVER = "ABD-RES-OVER"


def _chosen_path(notice: MedicaidNotice, code: str) -> Path:
    """One path to a step with this reason code, by ``PRIORITY`` when more than one group's path
    failed on it."""
    paths = reason_paths(notice.row, code)
    by_group = {
        group: path
        for path in paths
        for group in GROUPS
        if any(step.get("label") == LABELS[group] for step in path)
    }
    for group in PRIORITY:
        if group in by_group:
            return by_group[group]
    return paths[0]


def _income_over(notice: MedicaidNotice, code: str) -> dict[str, str]:
    """The income and the specific limit that failed. Read from the reason step itself
    (``path[-1]``, a ``compare`` with exactly the two values it compared as its inputs), not the
    whole path's merged scope: a step higher up the path names every group's limit at once
    (``qmb_limit``, ``qi_limit``, and so on), and a flat ``endswith("_limit")`` search over that
    merge would take whichever happens to be inserted first — not necessarily the one this step
    compared against."""
    leaf = _chosen_path(notice, code)[-1]
    values = {used["name"]: used["value"] for used in leaf.get("inputs", ())}
    limit = next(value for name, value in values.items() if name != "countable_income")
    return {"income": money(values["countable_income"]), "limit": money(limit)}


def _resources_over(notice: MedicaidNotice, code: str) -> dict[str, str]:
    """``ABD-RES-OVER`` for MSP or Extra Help (EAD and LTSS have their own standard and figures,
    future work, and never reach this dispatch: ``DISPATCH`` is keyed by ``row.rule_id``)."""
    amounts, figures = path_scope(_chosen_path(notice, code))
    standard = str(amounts["standard"])
    couple = len(amounts.get("people", ())) == 2 or "not_applying" in amounts
    key = "couple" if couple else "individual"
    if standard == "lis":
        parameter, table_key = "lis.resource_limits", key
    else:
        parameter, table_key = "msp.resource_limits", f"{standard}_{key}"
    limit = figures[parameter][table_key]
    return {"amount": money(amounts["countable_resources"]), "limit": money(limit)}


def _not_this_month(notice: MedicaidNotice, code: str) -> dict[str, str]:
    """``MSP-NOT-THIS-MONTH``: which group the person otherwise qualifies for, so the household
    knows the only problem is timing, not eligibility itself. ``msp_coverage_month`` only reaches
    this reason when at least one group is eligible or still pending verification for the month
    (coverage.py), so one of the two is always there to name. There is only ever one path to this
    code (it is the ``any_of`` combinator's own reason, not a per-group compare), so
    ``_chosen_path`` always returns the same path whichever way ``PRIORITY`` would have picked."""
    amounts, _ = path_scope(_chosen_path(notice, code))
    eligible = amounts.get("eligible_groups") or []
    undecided = amounts.get("undecided_groups") or []
    named = eligible or undecided
    return {"groups": ", ".join(LABELS[g] for g in GROUPS if g in named)}


def _no_figures(notice: MedicaidNotice, code: str) -> dict[str, str]:
    return {}


MSP_DISPATCH = {
    "MSP-NO-MEDICARE": _no_figures,
    "MSP-INCOME-OVER": _income_over,
    "MSP-OTHER-MEDICAID": _no_figures,
    "MSP-NOT-THIS-MONTH": _not_this_month,
    "MSP-QI-CLOSED": _no_figures,
    RESOURCES_OVER: _resources_over,
}

LIS_DISPATCH = {
    LIS_NO_MEDICARE: _no_figures,
    LIS_INCOME_OVER: _income_over,
    RESOURCES_OVER: _resources_over,
}


def msp(notice: MedicaidNotice, code: str) -> dict[str, str] | None:
    """The figures for an MSP reason code, from an ``msp.application`` determination."""
    found = MSP_DISPATCH.get(code)
    return found(notice, code) if found else None


def lis(notice: MedicaidNotice, code: str) -> dict[str, str] | None:
    """The figures for a Part D Extra Help reason code, from an ``lis.full_subsidy``
    determination. There is no application endpoint for Extra Help yet (#44), so nothing in the
    running system can reach this dispatch today; it is registered so a determination built
    directly from the rule, as a golden case or a test does, still gets full wording."""
    found = LIS_DISPATCH.get(code)
    return found(notice, code) if found else None


# Registering here, rather than in app.notices.medicaid or app.services.notices, keeps the
# shared framework unaware of any one program's reason codes; importing this module is what
# wires MSP's and Extra Help's figures into ``MedicaidNotice._reason_passage``.
DISPATCH[msp_application.id] = msp
DISPATCH[lis_full_subsidy.id] = lis

__all__ = ["RESOURCES_OVER", "lis", "msp"]
