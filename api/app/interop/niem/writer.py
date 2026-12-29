"""Writes one person's Medicaid record as a NIEM 6.0 message (#49).

What may be in the record, and who may have one, is ``app/interop/record.py``.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.interop.niem.message import MESSAGE, message
from app.interop.niem.schema import problems
from app.interop.record import ExchangeRefusedError, RecordReader


@dataclass
class NiemRun:
    """What was written. The counts are about nobody; ``message`` is about one person."""

    message: dict[str, Any]
    objects: Counter[str] = field(default_factory=Counter)
    left_out: Counter[str] = field(default_factory=Counter)


def write(session: Session, person_id: uuid.UUID, on: date, made: datetime) -> NiemRun:
    """The person's record on ``on``, made at ``made``. ``ExchangeRefusedError`` when it can't be
    written; ``PersonNotFoundError`` for nobody on record."""
    record = RecordReader(session).read(person_id, on, made)
    written = message(record, on, made)
    if wrong := problems(written):
        # Where, never what: a path in the message names nobody.
        raise ExchangeRefusedError("not a valid message: " + "; ".join(wrong))
    record.disclose(session)
    objects = {name: len(v) for name, v in written[MESSAGE].items() if isinstance(v, list)}
    return NiemRun(written, Counter(objects), record.left_out)
