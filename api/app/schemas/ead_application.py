"""The application contract for Medicaid for elders and adults with disabilities (#231):
docs/architecture/ead-application.md. The same as the Medicare Savings Program contract, without
Medicare, and with who found a person blind or disabled.
"""

from collections.abc import Iterator
from typing import Literal

from pydantic import Field

from app.models.status import DisabilitySource
from app.schemas.msp_application import ApplyingPersonIn, SsiApplicationIn
from app.schemas.snap_application import _Model, _Problem


class FindingIn(_Model):
    """That SSA, the State's review team (MART) or someone else found the person blind or
    disabled. What the person says themselves is ``disabled`` on the person."""

    type: Literal["disabled", "blind"]
    found_by: DisabilitySource


class EadPersonIn(ApplyingPersonIn):
    findings: list[FindingIn] = Field(max_length=2)


class EadApplicationIn(SsiApplicationIn[EadPersonIn]):
    def _person(self, i: int, person: EadPersonIn) -> Iterator[_Problem]:
        seen: set[str] = set()
        for j, finding in enumerate(person.findings):
            at: tuple[int | str, ...] = ("people", i, "findings", j)
            if finding.type in seen:
                yield "duplicate_finding", (*at, "type"), "One finding of each kind"
            seen.add(finding.type)
            if finding.found_by is DisabilitySource.SELF_REPORTED:
                message = "What the person says themselves is 'disabled' on the person"
                yield "answers_conflict", (*at, "found_by"), message
