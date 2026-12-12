"""Load the parameter files into Postgres, and read them back for rules (#21).

Loading is idempotent and never overwrites: a value whose content changed, or that left the
files, has its ``recorded_period`` closed, and the new content is recorded beside it. Reading
``as_of`` an earlier moment returns exactly the values held then, for replaying a
determination.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, literal, select, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.parameters import ParameterLoad, ParameterValueRecord
from app.params import Citation, ParameterSet, ParameterValue, decode_value, encode_value

log = get_logger(__name__)


@dataclass(frozen=True)
class LoadResult:
    added: int
    retired: int
    unchanged: int
    snapshot_hash: str


def _key(parameter_id: str, start: date) -> tuple[str, date]:
    return parameter_id, start


def _start(row: ParameterValueRecord) -> date:
    start = row.valid_period.lower
    if not isinstance(start, date):  # pragma: no cover (the loader always writes a start)
        raise ValueError(f"parameter value {row.id} has no start date")
    return start


def load_parameters(
    session: Session, values: Iterable[ParameterValue], source_ref: str | None = None
) -> LoadResult:
    """Make the current database values equal ``values``; record what changed."""
    wanted = {_key(v.parameter_id, v.start): v for v in values}
    current = {
        _key(r.parameter_id, _start(r)): r
        for r in session.scalars(
            select(ParameterValueRecord).where(func.upper_inf(ParameterValueRecord.recorded_period))
        )
    }
    stale = [
        r for k, r in current.items() if k not in wanted or r.content_hash != wanted[k].content_hash
    ]
    fresh = [
        v
        for k, v in wanted.items()
        if k not in current or current[k].content_hash != v.content_hash
    ]

    if stale:  # close first, so the new rows never overlap them in recorded time
        session.execute(
            update(ParameterValueRecord)
            .where(ParameterValueRecord.id.in_([r.id for r in stale]))
            .values(
                recorded_period=func.tstzrange(
                    func.lower(ParameterValueRecord.recorded_period), func.now(), literal("[)")
                )
            )
        )
    result = LoadResult(
        added=len(fresh),
        retired=len(stale),
        unchanged=len(wanted) - len(fresh),
        snapshot_hash=ParameterSet(wanted.values(), allow_drafts=True).snapshot_hash(),
    )
    load = ParameterLoad(
        source_ref=source_ref,
        snapshot_hash=result.snapshot_hash,
        added=result.added,
        retired=result.retired,
        unchanged=result.unchanged,
    )
    session.add(load)
    session.flush()
    for v in fresh:
        session.add(
            ParameterValueRecord(
                parameter_id=v.parameter_id,
                description=v.description,
                unit=v.unit,
                valid_period=Range(v.start, v.end, bounds="[)"),
                value=encode_value(v.value),
                citation_source=v.citation.source,
                citation_url=str(v.citation.url),
                provenance=v.provenance,
                approved_by=v.approved_by,
                change_ref=v.change_ref,
                content_hash=v.content_hash,
                load_id=load.id,
            )
        )
    session.flush()
    log.info(
        "parameters_loaded",
        added=result.added,
        retired=result.retired,
        unchanged=result.unchanged,
        snapshot_hash=result.snapshot_hash,
    )
    return result


def parameter_set(
    session: Session, as_of: datetime | None = None, *, allow_drafts: bool = False
) -> ParameterSet:
    """The values the database held at ``as_of`` (default: now)."""
    moment = func.now() if as_of is None else literal(as_of)
    rows = session.scalars(
        select(ParameterValueRecord).where(ParameterValueRecord.recorded_period.contains(moment))
    )
    return ParameterSet(
        (
            ParameterValue(
                parameter_id=r.parameter_id,
                description=r.description,
                unit=r.unit,
                start=_start(r),
                end=r.valid_period.upper,
                value=decode_value(r.unit, r.value),
                citation=Citation(source=r.citation_source, url=r.citation_url),
                provenance=r.provenance,
                approved_by=r.approved_by,
                change_ref=r.change_ref,
            )
            for r in rows
        ),
        allow_drafts=allow_drafts,
    )
