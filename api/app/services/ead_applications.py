"""Record an application for Medicaid for elders and adults with disabilities as self-attested
evidence, and decide it from the evidence on record (#231): docs/architecture/ead-application.md.
What all applications decided by the SSI method share is in ``SsiApplicationService``; each person
applying gets a determination of ``abd.ead_application``.

A person's age is on the last day of the month decided (65 "in or before the month",
210-RICR-40-05-1 section 1.9.2(A)(1)). Of the findings that a person is blind or disabled, one by
SSA or the State's review team counts first, then anyone else's.
"""

import calendar
import uuid
from datetime import date
from typing import Any

from app.core.logging import get_logger
from app.models.determinations import Determination
from app.models.status import DisabilityFact, DisabilitySource, DisabilityType
from app.rules import Program
from app.rules.programs.abd.ead import BINDING
from app.rules.programs.abd.ead_application import (
    EadApplicationFacts,
    EadPerson,
    ead_application,
)
from app.schemas.ead_application import EadApplicationIn, EadPersonIn
from app.services.evidence import Provenance
from app.services.ssi_applications import Read, SsiApplicationService, age_on

KINDS = {"disabled": DisabilityType.DISABLED, "blind": DisabilityType.BLIND}


log = get_logger(__name__)


class EadApplicationService(SsiApplicationService[EadApplicationIn, EadApplicationFacts]):
    PROGRAM = Program.NON_MAGI_MEDICAID
    ANSWERS = "ead_answers"
    KIND = "ead"
    RULE = ead_application
    TITLE = "elders and adults with disabilities"

    def group(self, row: Determination) -> str:
        """Medicaid for elders and adults with disabilities."""
        return "ead"

    def logged_recorded(self, application_id: uuid.UUID) -> None:
        log.info("ead_application_recorded", application_id=str(application_id))

    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        log.info(
            "ead_determined",
            application_id=str(application_id),
            determination_id=str(determination_id),
        )

    def record_person(
        self, body: EadApplicationIn, person: Any, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        assert isinstance(person, EadPersonIn)  # noqa: S101 (typed by the schema)
        for finding in person.findings:
            self.status.record_disability(
                who, KINDS[finding.type], finding.found_by, said, body.application_date
            )
        return {}

    def rule_input(self, read: Read, month: date) -> EadApplicationFacts:
        last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        found: dict[tuple[uuid.UUID, DisabilityType], DisabilityFact] = {}
        rows = read.reader.of_people(self.status.disability, DisabilityFact.person_id)
        # A binding finding comes first; of the others, any one.
        for row in sorted(rows, key=lambda r: r.determined_by in BINDING):
            found[(row.person_id, row.disability_type)] = row

        def finding(p: uuid.UUID, kind: DisabilityType) -> dict[str, Any]:
            row = found.get((p, kind))
            name = kind.value
            if row is None:
                return {}
            by: DisabilitySource = row.determined_by
            return {name: by, f"{name}_verification": row.verification_status}

        def person(p: uuid.UUID) -> EadPerson:
            return EadPerson(
                person=read.refs[p],
                age=age_on(read.born[p].date_of_birth, last) if p in read.born else None,
                **finding(p, DisabilityType.BLIND),
                **finding(p, DisabilityType.DISABLED),
            )

        return EadApplicationFacts(
            applicant=str(read.applicant),
            applying=[str(p) for p in read.applying],
            spouse_at_home=str(read.at_home) if read.at_home else None,
            people=[person(p) for p in read.refs],
            income=read.income,
            resources=read.resources,
            asset_data=read.assets,
            income_data=read.income_found,
        )
