"""Citizenship and immigration status on an application decided by the SSI method (#43): MSP, EAD
and LTSS.

Every Medicaid applicant has to be a citizen, a national or a non-citizen with an eligible status:
210-RICR-10-00-3 section 3.7(A) makes no exception for a group, 210-RICR-40-05-1 section
1.6.2(A)(1) and 210-RICR-50-00-1 section 1.8.3(A)(3)(a) send EAD and LTSS applicants to it, and
CMS counts the Medicare Savings Programs among the benefits that Social Security Act 1903(v)(5)
limits (SHO #26-001, footnote 14 and page 7). So the rule is MAGI's, ``magi.immigration_status``,
with the same five-year wait and the same 90 days to prove a status, covered meanwhile.

Someone who receives SSI is not excepted: from October 1, 2026 their status is verified separately
(210-RICR-40-05-1 section 1.6.4(A)).

Each application rule adds it with ``having_status``, which changes nothing when the input holds
no ``immigration``: every decision stored before it was read replays as it was.
"""

from app.rules import Criterion, RuleContext
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.immigration import (
    OPPORTUNITY_ENDS,
    PROVISIONAL,
    StatusFacts,
    immigration_status_v2,
)


def having_status(
    ctx: RuleContext,
    label: str,
    result: Criterion,
    immigration: dict[Ref, StatusFacts] | None,
    applicant: Ref,
) -> Criterion:
    """``result``, the decision of an application rule, together with the applicant's citizenship
    or immigration status. A status nobody gave stays open, and is never a denial."""
    if immigration is None:
        return result
    status = ctx.apply(immigration_status_v2, immigration.get(applicant) or StatusFacts())
    for name in (PROVISIONAL, OPPORTUNITY_ENDS):
        if (found := status.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    return ctx.all_of(label, status, result)


__all__ = ["having_status"]
