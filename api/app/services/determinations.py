"""Record determinations immutably, replay them exactly, and grant eligibility segments (#23).

``determine`` evaluates a top-level rule, one that takes a single Pydantic model, against the
parameters in force *now* (recorded time), and stores everything needed to reproduce the
result. ``replay`` rebuilds the input from its snapshot, reads the parameters exactly as they
were held then (``params_as_of``), evaluates the rule again with today's code, and reports
whether the trace is identical. It names what differs if not, and whether the code changed.

In DEMO MODE a determination may use figures that nobody has reviewed. It lists them for good
(``draft_parameters``) and can't make anyone eligible: docs/architecture/demo-mode.md.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, literal, select, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.db.temporal import EvidenceSource
from app.models.determinations import Determination, DeterminationReport, EligibilitySegment
from app.rules import (
    DERIVED,
    REGISTRY,
    Criterion,
    EvaluationDates,
    Evaluator,
    Outcome,
    Program,
    RuleDef,
    RuleError,
    RuleRegistry,
    input_model,
)
from app.rules.programs.magi.community_engagement import ASKED, RESULT
from app.services.audit import audit_rows
from app.services.parameters import parameter_set


class DeterminationError(Exception):
    """A determination cannot be recorded or replayed as asked."""


@dataclass(frozen=True)
class ReplayResult:
    determination_id: uuid.UUID
    identical: bool
    outcome: Outcome
    original_outcome: Outcome
    code_changed: bool  # a different release or rule declarations than when recorded
    differences: list[str]  # JSON paths in the trace that differ (never their values)


def _sha256(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def input_type(rule_def: RuleDef[Any]) -> type[BaseModel]:
    """The Pydantic model a top-level rule takes (see ``app.rules.input_model``)."""
    try:
        return input_model(rule_def)
    except RuleError as exc:
        raise DeterminationError(f"{exc}; it cannot be recorded") from exc


def _dates_dict(dates: EvaluationDates) -> dict[str, str | None]:
    return {k: (v.isoformat() if v else None) for k, v in vars(dates).items()}


def _dates_from(raw: dict[str, str | None]) -> EvaluationDates:
    return EvaluationDates(**{k: (date.fromisoformat(v) if v else None) for k, v in raw.items()})


def _uses_fti(trace: Criterion) -> bool:
    return any(i.source == EvidenceSource.FDSH_IRS for n in trace.walk() for i in n.inputs)


def conclusions(determination: Determination) -> dict[str, Any]:
    """What the rule concluded, by name: the values it worked out at the top of the trace, such
    as an allotment or the facts still needed. In the JSON form the trace stores."""
    return concluded_from(determination.trace["inputs"])


def concluded_from(inputs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The same, from the inputs at the top of a trace."""
    return {
        i["name"]: i["value"] for i in inputs if i["source"] == DERIVED and not i["derived_from"]
    }


# What a rule concluded that reports read (``DeterminationReport.concluded``). A report that reads
# another needs it here, and a migration that copies it for the decisions already made.
REPORTED = (
    "expedited",  # SNAP: entitled to expedited service
    "certification_months",  # SNAP
    "certification_type",  # SNAP: esap or not
    "coverage_group",  # MAGI
    RESULT,  # MAGI: how community engagement was met
    ASKED,  # MAGI: its notice is a notice of noncompliance
)
LATE = ("late_on_day_30", "late_after_period")


def report_of(
    row: Determination, snapshot: dict[str, Any], trace: dict[str, Any]
) -> DeterminationReport:
    """What reports read of a determination. Nothing from a snapshot or trace with federal tax
    information: those stay in the ``fti`` schema (#88)."""
    if row.fti:
        return DeterminationReport(
            determination_id=row.id,
            person_id=row.person_id,
            recertifies=None,
            late=[],
            concluded={},
        )
    renews = snapshot.get("recertifies")
    concluded = concluded_from(trace.get("inputs") or [])
    return DeterminationReport(
        determination_id=row.id,
        person_id=row.person_id,
        recertifies=date.fromisoformat(renews) if renews else None,
        late=[
            {"fact": n["fact"], "given_on": n.get("given_on")}
            for key in LATE
            for n in snapshot.get(key) or []
        ],
        concluded={k: v for k, v in concluded.items() if k in REPORTED},
    )


def differences(old: Any, new: Any, path: str = "$") -> list[str]:
    """Paths where two JSON documents differ."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            p
            for k in sorted(old.keys() | new.keys())
            for p in differences(old.get(k), new.get(k), f"{path}.{k}")
        ]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [
            p
            for i, (a, b) in enumerate(zip(old, new, strict=True))
            for p in differences(a, b, f"{path}[{i}]")
        ]
    return [] if old == new else [path]


class DeterminationService:
    def __init__(self, session: Session, registry: RuleRegistry = REGISTRY) -> None:
        self.session = session
        self.registry = registry

    def determine(
        self,
        rule_def: RuleDef[Any],
        subject: BaseModel,
        *,
        person_id: uuid.UUID,
        dates: EvaluationDates,
        evidence_as_of: datetime,
        application_id: uuid.UUID | None = None,
        other_person_ids: Iterable[uuid.UUID] = (),
    ) -> Determination:
        """Evaluate and store. ``evidence_as_of`` is the recorded time the inputs were read at.

        ``other_person_ids``: everyone besides ``person_id`` the input has facts about. The audit
        log names them too, and ``grant`` can make any of them eligible."""
        model = input_type(rule_def)
        if not isinstance(subject, model):
            raise DeterminationError(f"{rule_def.id} takes {model.__name__}")
        params_as_of = self.session.scalar(select(func.clock_timestamp()))
        params = parameter_set(
            self.session, as_of=params_as_of, allow_drafts=get_settings().demo_mode
        )
        trace = Evaluator(params, dates, self.registry).evaluate(rule_def, subject)
        fti = _uses_fti(trace)
        context = current_context()
        if fti and not context.fti_access:
            # Its snapshot and trace hold FTI, which only a context with access may write (#88).
            raise DeterminationError(
                "recording a determination that uses federal tax information needs FTI access"
            )
        ref = trace.rule
        if ref is None:  # pragma: no cover (the evaluator always attaches the rule)
            raise DeterminationError(f"{rule_def.id} returned no rule reference")
        snapshot = subject.model_dump(mode="json")
        stored_trace = trace.to_dict()
        row = Determination(
            person_id=person_id,
            other_person_ids=[p for p in other_person_ids if p != person_id],
            application_id=application_id,
            program=ref.program,
            rule_id=ref.id,
            rule_version=ref.version,
            dates=_dates_dict(dates),
            evidence_as_of=evidence_as_of,
            params_as_of=params_as_of,
            param_snapshot_hash=params.snapshot_hash(),
            draft_parameters=sorted(params.drafts_used),
            release_ref=get_settings().release_ref,
            ruleset_fingerprint=self.registry.fingerprint(),
            input_type=f"{model.__module__}.{model.__qualname__}",
            fti=fti,
            outcome=trace.outcome,
            reason_codes=trace.reason_codes(),
            created_by=context.actor_id,
        )
        # With FTI, these go to the fti schema, never the public table (IRS Pub 1075, #88).
        row.input_snapshot, row.input_hash = snapshot, _sha256(snapshot)
        row.trace, row.trace_hash = stored_trace, _sha256(stored_trace)
        self.session.add(row)
        self.session.flush()
        self.session.add(report_of(row, snapshot, stored_trace))
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def get(self, determination_id: uuid.UUID) -> Determination:
        row = self.session.get(Determination, determination_id)
        if row is None:
            raise LookupError(f"determination {determination_id} not found")
        return row

    def replay(self, determination_id: uuid.UUID) -> ReplayResult:
        row = self.get(determination_id)
        handle = self.registry.versions(row.rule_id)[0]  # the evaluator picks the version by date
        subject = input_type(handle).model_validate(row.input_snapshot)
        # This decides nothing, so it may use the drafts that the decision used.
        params = parameter_set(self.session, as_of=row.params_as_of, allow_drafts=row.demo)
        trace = Evaluator(params, _dates_from(row.dates), self.registry).evaluate(handle, subject)
        found = differences(row.trace, trace.to_dict())
        if params.snapshot_hash() != row.param_snapshot_hash:
            found.insert(0, "parameters")
        return ReplayResult(
            determination_id=row.id,
            identical=not found,
            outcome=trace.outcome,
            original_outcome=row.outcome,
            code_changed=(
                row.release_ref != get_settings().release_ref
                or row.ruleset_fingerprint != self.registry.fingerprint()
            ),
            differences=found,
        )

    # -- eligibility segments -----------------------------------------------------------

    def grant(
        self,
        determination: Determination,
        start: date,
        end: date | None = None,
        eligibility_group: str | None = None,
        *,
        person_id: uuid.UUID | None = None,
    ) -> EligibilitySegment:
        """Record that ``determination`` makes ``person_id`` (by default, who applied) eligible
        over ``[start, end)``.

        Current segments it overlaps are closed in recorded time; any part of them outside the
        new period is recorded again, unchanged, so nothing earlier is lost."""
        if determination.outcome is not Outcome.PASS:
            raise DeterminationError("only a determination that passed can grant eligibility")
        if determination.demo:
            raise DeterminationError("a determination made in DEMO MODE grants no eligibility")
        if end is not None and end <= start:
            raise DeterminationError("a segment must end after it starts")
        person_id = person_id or determination.person_id
        if person_id not in (determination.person_id, *determination.other_person_ids):
            raise DeterminationError("the determination is not about this person")
        period = Range(start, end, bounds="[)")
        overlapping = self.current(person_id, determination.program, period)
        self._close(overlapping)
        created: list[EligibilitySegment] = []
        for old in overlapping:
            lower: date = old.period.lower  # type: ignore[assignment]
            upper: date | None = old.period.upper
            if lower < start:
                created.append(self._segment(old, lower, start, ended_by=determination.id))
            if end is not None and (upper is None or upper > end):
                created.append(self._segment(old, end, upper))
        segment = EligibilitySegment(
            person_id=person_id,
            program=determination.program,
            eligibility_group=eligibility_group,
            period=period,
            determination_id=determination.id,
        )
        self.session.add_all([*created, segment])
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [*created, segment])
        return segment

    def end(self, determination: Determination, start: date, *, person_id: uuid.UUID) -> None:
        """Record that ``person_id`` is not eligible from ``start`` on, because of
        ``determination``, a later decision on the same application. What an earlier decision on
        it granted is cut short there. Eligibility from another application is left alone.

        Callers make sure that benefits may end on that day: a household has to be told before
        they are reduced or ended."""
        if determination.outcome not in (Outcome.PASS, Outcome.FAIL):
            raise DeterminationError("only a decision can end eligibility")
        if determination.demo:
            raise DeterminationError("a determination made in DEMO MODE ends no eligibility")
        if determination.application_id is None:
            raise DeterminationError("the determination is not about an application")
        if person_id not in (determination.person_id, *determination.other_person_ids):
            raise DeterminationError("the determination is not about this person")
        ending = [
            s
            for s in self.current(person_id, determination.program, Range(start, None, bounds="[)"))
            if self.get(s.determination_id).application_id == determination.application_id
        ]
        self._close(ending)
        kept = [
            self._segment(old, old.period.lower, start, ended_by=determination.id)
            for old in ending
            if old.period.lower is not None and old.period.lower < start
        ]
        self.session.add_all(kept)
        self.session.flush()
        if kept:
            audit_rows(self.session, AuditAction.CREATE, kept)

    def continue_until(
        self, segment: EligibilitySegment, until: date, *, ended_by: Determination
    ) -> None:
        """Record that ``segment``, which ends before ``until``, goes on until then instead,
        because ``ended_by`` (a decision at renewal that gives less) could not take effect
        sooner: its notice of adverse action came too late (42 CFR 431.211). Anything granted
        since in the months between, such as the lesser group ``ended_by`` gives, starts at
        ``until`` instead. Nothing on record is changed: every segment is recorded again."""
        if ended_by.outcome not in (Outcome.PASS, Outcome.FAIL):
            raise DeterminationError("only a decision can end eligibility")
        if ended_by.demo:
            raise DeterminationError("a determination made in DEMO MODE ends no eligibility")
        lower, upper = segment.period.lower, segment.period.upper
        if lower is None or upper is None or upper >= until:
            raise DeterminationError("only a segment that ends before then can go on until then")
        between = Range(upper, until, bounds="[)")
        since = [
            s
            for s in self.current(segment.person_id, segment.program, between)
            if s.id != segment.id
        ]
        self._close([segment, *since])
        created = [self._segment(segment, lower, until, ended_by=ended_by.id)]
        for old in since:
            old_lower: date = old.period.lower  # type: ignore[assignment]
            if old_lower < upper:
                created.append(self._segment(old, old_lower, upper))
            if old.period.upper is None or old.period.upper > until:
                created.append(self._segment(old, until, old.period.upper))
        self.session.add_all(created)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, created)

    def current(
        self, person_id: uuid.UUID, program: Program, period: Range[date]
    ) -> list[EligibilitySegment]:
        """The person's segments on record now that overlap ``period``."""
        return list(
            self.session.scalars(
                select(EligibilitySegment).where(
                    EligibilitySegment.person_id == person_id,
                    EligibilitySegment.program == program,
                    func.upper_inf(EligibilitySegment.recorded_period),
                    EligibilitySegment.period.overlaps(period),
                )
            )
        )

    def _close(self, segments: list[EligibilitySegment]) -> None:
        """They are no longer what is on record, as of now."""
        if segments:
            self.session.execute(
                update(EligibilitySegment)
                .where(EligibilitySegment.id.in_([s.id for s in segments]))
                .values(
                    recorded_period=func.tstzrange(
                        func.lower(EligibilitySegment.recorded_period), func.now(), literal("[)")
                    )
                )
            )

    def _segment(
        self,
        old: EligibilitySegment,
        start: date,
        end: date | None,
        *,
        ended_by: uuid.UUID | None = None,
    ) -> EligibilitySegment:
        """Part of a segment, recorded again. ``ended_by``: the decision that cut it short."""
        return EligibilitySegment(
            person_id=old.person_id,
            program=old.program,
            eligibility_group=old.eligibility_group,
            period=Range(start, end, bounds="[)"),
            determination_id=old.determination_id,
            ended_by_determination_id=ended_by or old.ended_by_determination_id,
        )

    def segments(
        self, person_id: uuid.UUID, program: Program, as_of: datetime | None = None
    ) -> list[EligibilitySegment]:
        """The person's segments for ``program`` as recorded at ``as_of`` (default now)."""
        moment = func.now() if as_of is None else literal(as_of)
        return list(
            self.session.scalars(
                select(EligibilitySegment)
                .where(
                    EligibilitySegment.person_id == person_id,
                    EligibilitySegment.program == program,
                    EligibilitySegment.recorded_period.contains(moment),
                )
                .order_by(func.lower(EligibilitySegment.period))
            )
        )
