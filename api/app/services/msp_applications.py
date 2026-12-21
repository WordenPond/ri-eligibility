"""Record a Medicare Savings Program application as self-attested evidence, and decide it from the
evidence on record (#231): docs/architecture/msp-application.md. What all applications decided by
the SSI method share is in ``SsiApplicationService``; each person applying gets a determination of
``msp.application``.
"""

import uuid
from datetime import date
from typing import Any

from app.core.logging import get_logger
from app.models.determinations import Determination
from app.models.status import DisabilityFact, DisabilityType, MedicareEntitlement, MedicarePart
from app.rules import Program
from app.rules.programs.msp.application import MspApplicationFacts, MspPerson, msp_application
from app.schemas.magi_application import MagiMedicareIn
from app.schemas.msp_application import MedicareIn, MspApplicationIn, MspPersonIn
from app.services.determinations import conclusions
from app.services.evidence import Provenance
from app.services.ssi_applications import Read, SsiApplicationService, age_on

log = get_logger(__name__)


class MspApplicationService(SsiApplicationService[MspApplicationIn, MspApplicationFacts]):
    PROGRAM = Program.MSP
    ANSWERS = "msp_answers"
    RULE = msp_application
    TITLE = "Medicare Savings Program"

    def group(self, row: Determination) -> str | None:
        """The group the month was placed in."""
        found = conclusions(row).get("msp_group")
        return str(found) if found is not None else None

    def logged_recorded(self, application_id: uuid.UUID) -> None:
        log.info("msp_application_recorded", application_id=str(application_id))

    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        log.info(
            "msp_determined",
            application_id=str(application_id),
            determination_id=str(determination_id),
        )

    def record_person(
        self, body: MspApplicationIn, person: Any, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        assert isinstance(person, MspPersonIn)  # noqa: S101 (typed by the schema)
        on = body.application_date
        self.record_parts(person.medicare, who, said, on)
        mine = person.ref == body.applicant
        return self.own_answers(
            person.medicare,
            body.extra_help_filed_on if mine else None,
            body.objected_to_msp_application if mine else None,
        )

    def record_parts(
        self, medicare: MedicareIn | MagiMedicareIn, who: uuid.UUID, said: Provenance, on: date
    ) -> None:
        """The parts of Medicare a person has."""
        if medicare.part_a in ("premium_free", "bought"):
            free = medicare.part_a == "premium_free"
            self.status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
        if medicare.part_b:
            self.status.record_medicare(who, MedicarePart.B, said, on)

    def own_answers(
        self, medicare: MedicareIn, filed: date | None, objected: bool | None
    ) -> dict[str, object]:
        """What only this application asks (``msp_answers``): ``filed``, when the person applied
        for Extra Help, and ``objected`` to its being an application here."""
        return {
            "without_part_a": True if medicare.part_a == "none" else None,
            "may_buy_part_a_after_work": medicare.may_buy_part_a_after_work,
            "part_b_immunosuppressive_only": medicare.part_b_immunosuppressive_only,
            "extra_help_filed_on": filed.isoformat() if filed else None,
            "objected_to_msp_application": objected,
        }

    def rule_input(self, read: Read, month: date) -> MspApplicationFacts:
        facts = read.reader
        parts: dict[uuid.UUID, set[MedicarePart]] = {}
        for row in facts.of_people(self.status.medicare, MedicareEntitlement.person_id):
            parts.setdefault(row.person_id, set()).add(row.part)
        disabled: dict[uuid.UUID, set[DisabilityType]] = {}
        for found in facts.of_people(self.status.disability, DisabilityFact.person_id):
            disabled.setdefault(found.person_id, set()).add(found.disability_type)

        def person(p: uuid.UUID) -> MspPerson:
            said = read.answers.get(p, {})
            part_a = (
                True
                if MedicarePart.A in parts.get(p, set())
                else (False if said.get("without_part_a") else None)
            )
            filed = said.get("extra_help_filed_on")
            return MspPerson(
                person=read.refs[p],
                age=age_on(read.born[p].date_of_birth, read.on) if p in read.born else None,
                blind=DisabilityType.BLIND in disabled.get(p, set()),
                disabled=DisabilityType.DISABLED in disabled.get(p, set()),
                part_a=part_a,
                part_b_immunosuppressive=bool(said.get("part_b_immunosuppressive_only")),
                may_buy_part_a_after_work=said.get("may_buy_part_a_after_work"),
                lis_application_date=date.fromisoformat(filed) if filed else None,
                objected_to_msp_application=bool(said.get("objected_to_msp_application")),
            )

        mine = read.answers.get(read.applicant, {})
        return MspApplicationFacts(
            income_and_resources_reported=not mine.get("figures_not_reported"),
            applicant=str(read.applicant),
            applying=[str(p) for p in read.applying],
            spouse_at_home=str(read.at_home) if read.at_home else None,
            people=[person(p) for p in read.refs],
            income=read.income,
            resources=read.resources,
            asset_data=read.assets,
            income_data=read.income_found,
        )
