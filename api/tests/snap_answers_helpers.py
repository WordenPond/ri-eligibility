"""A SNAP application on which everything after filing goes through the endpoints of #124."""

import uuid
from typing import Any

from tests.test_snap_determinations import FILED, URL, Body, Family

LATER = "2026-11-20"  # when the household or another source says something more
PROOF: Body = {"source": "document", "reported_on": LATER, "verified": True}
SAID: Body = {"source": "self_attested", "reported_on": LATER}


class Worker(Family):
    def post(self, path: str, body: Body, status: int = 200, **headers: str) -> Body:
        url = f"{URL}/{self.application}{path}"
        response = self.api.post(url, json=body, headers=self.worker | headers)
        assert response.status_code == status, response.text
        return response.json()  # type: ignore[no-any-return]

    def path(self, request: str, about: str | None = None) -> str:
        """``about``: a ref, the id of a person or record, or nothing for the household."""
        if request in (
            "household",
            "energy-assistance",
            "heating-or-cooling",
            "relationships",
            "interview",
            "race-ethnicity",
        ):
            return f"/{request}"
        if request in ("income", "expenses", "resources"):
            return f"/{request}/{about}"
        return f"/people/{self.ids.get(about or '', about)}/{request}"

    def say(
        self, request: str, about: str | None, answers: Body, how: Body = SAID, **more: Any
    ) -> list[Body]:
        """Record an answer, and give the records as they are afterwards."""
        body = {"answers": answers} | how | more
        return self.post(self.path(request, about), body)["records"]  # type: ignore[no-any-return]

    def refused(
        self,
        request: str,
        about: str | None,
        answers: Body,
        how: Body = SAID,
        status: int = 422,
        **more: Any,
    ) -> tuple[str, list[Any]]:
        """The type and place of the one error. Nothing may have been written."""
        before = self.records()
        body = {"answers": answers} | how | more
        (problem,) = self.post(self.path(request, about), body, status)["detail"]
        assert set(problem) <= {"type", "loc", "msg", "ctx"}
        assert self.records() == before
        return problem["type"], problem["loc"]

    def act(self, record: Body, action: str, status: int = 200, **more: Any) -> Body:
        when = {
            "verify": {"source": "document", "verified_on": LATER},
            "rule-out": {"source": "document", "verified_on": LATER},
            "contradict": {"contradicted_by": "swica", "found_on": LATER},
            "uscis-check": {"sent_on": LATER},
        }[action]
        body = {"version": record["version"]} | when | more
        return self.post(f"/records/{record['record_id']}/{action}", body, status)

    def on_record(self) -> Body:
        response = self.api.get(f"{URL}/{self.application}/records", headers=self.worker)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def records(self, kind: str | None = None, ref: str | None = None) -> list[Body]:
        about = None if ref is None else str(self.ids[ref])
        return [
            r
            for r in self.on_record()["records"]
            if kind in (None, r["kind"]) and about in (None, r["person_id"])
        ]

    def record(self, what: str, ref: str | None = None, /, **answers: Any) -> Body:
        """The one record of this kind (about ``ref``, with these answers)."""
        (found,) = [r for r in self.records(what, ref) if answers.items() <= r["answers"].items()]
        return found

    def answer_everything(self) -> None:
        """What the form doesn't ask and every household is asked afterwards."""
        home = self.home["address"]
        address = {k: home[k] for k in ("line1", "city", "state")} | {"zip5": home["zip"]}
        answers = {"living_arrangement": "private_residence", "address": address}
        self.say("home", "ana", answers)
        for ref, person in zip(self.ids, self.home["people"], strict=False):
            self.say("ssn", ref, {"number": person["ssn"]})
            self.say("disqualifications", ref, {"disqualifications": []})
        self.say("household", None, {"farmworker": False})
        on = max(self.applied.isoformat(), LATER)
        interviewed = {"outcome": "held", "on": on, "method": "telephone"}
        self.say("interview", None, interviewed)  # the worker's own record (#45)

    def settle_proof(self, shown: Body) -> None:
        """Verify each open fact with the request that the decision itself names for it."""
        for fact in shown["facts_to_verify"]:
            records = {r["record_id"]: r for r in self.records()}
            record = records[fact["fact_id"]]
            if "verify" in fact["record_actions"]:
                if record["verification"] != "verified":  # several facts can be on one record
                    self.act(record, "verify")
                continue
            (request,) = fact["answer_with"]
            assert request["request"] == "resources"
            resource = records[request["record_id"]]
            says = resource["answers"]
            owners = [o | {"can_access": True} for o in says["owners"]]
            everything = {"value": says["value"], "owed": "0", "owners": owners}
            version = resource["version"]
            self.say("resources", request["record_id"], everything, PROOF, version=version)

    def event_count(self) -> int:
        from sqlalchemy import func, select

        from app.models.audit import AuditEvent

        found = self.session.scalar(select(func.count()).select_from(AuditEvent))
        self.session.commit()
        return found or 0


def person_id(record: Body) -> uuid.UUID:
    return uuid.UUID(record["person_id"])


__all__ = ["FILED", "LATER", "PROOF", "SAID", "Worker", "person_id"]
