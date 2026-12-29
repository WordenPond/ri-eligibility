"""Copies of the examples, at any volume, straight into the tables.

A copy is the same household as another family would have it: every id is new, and so are the
names, the Social Security numbers (synthetic ones only), the street number and the worker. It is
moved back by whole months, so a year of history builds up. The rows a rule wrote stay as it wrote
them, so what a page reads is as large and as connected as in a real case.
"""

import json
import random
import re
import time
from calendar import monthrange
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from itertools import accumulate
from pathlib import Path
from typing import Any

from app.core.crypto import FieldCipher
from app.models.person import IdentifierType
from app.services.person import identifier_context
from app.synthetic.generator import FAMILY, GIVEN_FEMALE, GIVEN_MALE
from loadtest.examples import columns, listed, tables
from loadtest.office import WORKER, connect

TOKEN = re.compile(
    r"(?P<id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"|(?P<day>\b20(?:2[5-9]|3\d)-\d\d-\d\d)|(?P<worker>" + WORKER + ")"
)
WORKERS = 400
MOST_MONTHS_BACK = 11
MOST_PEOPLE = 10  # in one example, so that no two copies share a Social Security number
BATCH = 100
SERIALS = 9999  # 0001 to 9999
GROUPS = 49  # 01 to 49: never an ITIN's


@dataclass(frozen=True)
class Cut:
    """An example's rows of one table, cut at everything a copy changes: ``pieces[0]``, then for
    each change what it is and the text after it."""

    table: str
    pieces: tuple[str, ...]
    changes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Cast:
    name: str
    weight: float
    applications: int
    months_back: int
    cuts: tuple[Cut, ...]
    ids: tuple[str, ...]  # every one in it, in order


def months_back(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def ssn(number: int) -> str:
    """The ``number``-th synthetic Social Security number: 9xx, group 01 to 49."""
    rest, serial = divmod(number, SERIALS)
    area, group = divmod(rest, GROUPS)
    if area > 99:
        raise ValueError("there are no more synthetic Social Security numbers")
    return f"9{area:02d}{group + 1:02d}{serial + 1:04d}"


def _cut(table: str, text: str) -> Cut:
    pieces, changes, at = [], [], 0
    for found in TOKEN.finditer(text):
        pieces.append(text[at : found.start()])
        changes.append((str(found.lastgroup), found.group()))
        at = found.end()
    pieces.append(text[at:])
    return Cut(table, tuple(pieces), tuple(changes))


def casts(work: Path, today: date) -> list[Cast]:
    order = [t.fullname for t in tables()]
    found = []
    for example in json.loads((work / "examples.json").read_text()):
        back = 0 if example["open"] else MOST_MONTHS_BACK
        if example["renewal_due"]:
            # Never so far that its renewal was due long ago: that would have been decided since.
            due = date.fromisoformat(example["renewal_due"])
            back = min(back, max(0, (due.year - today.year) * 12 + due.month - today.month))
        rows = example["rows"]
        cuts = tuple(_cut(t, rows[t]) for t in order if t in rows)
        ids = {was for c in cuts for kind, was in c.changes if kind == "id"}
        name, weight, applications = (example[k] for k in ("name", "weight", "applications"))
        found.append(Cast(name, weight, applications, back, cuts, tuple(sorted(ids))))
    return found


class Copier:
    def __init__(self, cast: Cast, number: int, cipher: FieldCipher) -> None:
        self.cast, self.number, self.cipher = cast, number, cipher
        self.random = random.Random(number)  # noqa: S311 (made-up households, the same each run)
        self.back = self.random.randint(0, cast.months_back)
        self.worker = f"load-worker-{self.random.randrange(1, WORKERS + 1):04d}"
        self.ids = self._new_ids()
        self.days: dict[str, str] = {}
        self.numbers = 0

    def _changed(self, kind: str, was: str) -> str:
        if kind == "worker":
            return self.worker
        if kind == "day":
            if was not in self.days:
                self.days[was] = months_back(date.fromisoformat(was), self.back).isoformat()
            return self.days[was]
        return self.ids[was]

    def _new_ids(self) -> dict[str, str]:
        """In the order of the old ones, since a couple is recorded with the lower id first."""
        made = []
        for _ in self.cast.ids:
            h = f"{self.random.getrandbits(128):032x}"
            made.append(f"{h[:8]}-{h[8:12]}-4{h[13:16]}-a{h[17:20]}-{h[20:]}")
        return dict(zip(self.cast.ids, sorted(made), strict=True))

    def rows(self) -> Iterator[tuple[str, str]]:
        for cut in self.cast.cuts:
            made = [cut.pieces[0]]
            for (kind, was), after in zip(cut.changes, cut.pieces[1:], strict=True):
                made.append(self._changed(kind, was))
                made.append(after)
            yield cut.table, "".join(made)

    def about(self, table: str, row: dict[str, str]) -> None:
        """What one row about a person or a home says that no two households share."""
        if table == "person_name":
            row["given_name"] = self.random.choice(GIVEN_FEMALE + GIVEN_MALE)
            row["family_name"] = self.random.choice(FAMILY)
        elif table == "address":
            was, street = row["line1"], row["line1"].split(" ", 1)[1]
            row["line1"] = f"{self.number + 1} {street}"
            key = row["normalized_key"]
            if not key.upper().startswith(was.upper()):
                raise ValueError("an address's key no longer begins with its first line")
            row["normalized_key"] = row["line1"].upper() + key[len(was) :]
        elif table == "person_identifier":
            if row["id_type"] != IdentifierType.SSN:
                raise ValueError("only Social Security numbers can be made up for a copy")
            if self.numbers == MOST_PEOPLE:
                raise ValueError(f"an example has more than {MOST_PEOPLE} Social Security numbers")
            value = ssn(self.number * MOST_PEOPLE + self.numbers)
            self.numbers += 1
            context = identifier_context(row["person_id"], IdentifierType.SSN)  # type: ignore[arg-type]
            row["value_ciphertext"] = self.cipher.encrypt(value, context)
            row["value_blind_index"] = self.cipher.blind_index(value, IdentifierType.SSN.value)
            row["last4"] = value[-4:]


PARTICULAR = ("person_name", "address", "person_identifier")


def copy_of(cast: Cast, number: int, cipher: FieldCipher) -> dict[str, str]:
    """Every row of one copy, as COPY reads them, by table."""
    copier, out = Copier(cast, number, cipher), {}
    names = {t.fullname: columns(t) for t in tables() if t.name in PARTICULAR}
    for table, text in copier.rows():
        if table in names:
            lines = []
            for line in text.splitlines():
                row = dict(zip(names[table], line.split("\t"), strict=True))
                copier.about(table, row)
                lines.append("\t".join(row.values()) + "\n")
            text = "".join(lines)
        out[table] = text
    return out


def chosen(found: list[Cast], number: int) -> Cast:
    """Which example the ``number``-th copy is of: always the same one."""
    totals = list(accumulate(c.weight for c in found))
    pick = random.Random(-number - 1)  # noqa: S311 (made-up households, the same each run)
    return pick.choices(found, cum_weights=totals)[0]


def _load(work: Path, today: date, numbers: range, audited: int) -> int:
    """One process's share. The audit log is one chain, which its trigger writes a row at a time,
    so only copies below ``audited`` bring their events."""
    found, cipher, loaded = casts(work, today), FieldCipher(), 0
    everything = {t.fullname: listed(t) for t in tables()}
    with connect() as db:
        db.execute("SET synchronous_commit = off")
        db.commit()
        for start in range(0, len(numbers), BATCH):
            rows: dict[str, list[str]] = {}
            for number in numbers[start : start + BATCH]:
                cast = chosen(found, number)
                loaded += cast.applications
                for table, text in copy_of(cast, number, cipher).items():
                    if table != "audit_event" or number < audited:
                        rows.setdefault(table, []).append(text)
            for table, names in everything.items():
                if table in rows and table != "audit_event":
                    _copy(db, table, names, rows[table])
            db.commit()
            if "audit_event" in rows:
                _copy(db, "audit_event", everything["audit_event"], rows["audit_event"])
                db.commit()
    return loaded


def _copy(db: Any, table: str, names: str, rows: list[str]) -> None:
    with db.cursor().copy(f"COPY {table} ({names}) FROM STDIN") as into:
        into.write("".join(rows))


def load(work: Path, first: int, last: int, audited: int, processes: int, today: date) -> int:
    """Copies ``first`` up to ``last``. Returns how many applications they brought."""
    began = time.monotonic()
    with connect() as db:
        for back in range(MOST_MONTHS_BACK + 2):
            month = months_back(today.replace(day=1), back)
            db.execute("SELECT rie_audit_ensure_partition(%s)", [month])
        db.execute(
            "INSERT INTO staff_member (id, actor_id, username, roles) SELECT gen_random_uuid(), "
            "w, w, ARRAY['eligibility_worker'] FROM (SELECT 'load-worker-' || lpad(n::text, 4, "
            "'0') AS w FROM generate_series(1, %s) n) s ON CONFLICT DO NOTHING",
            [WORKERS],
        )
    shares = [range(first + n, last, processes) for n in range(processes)]
    with ProcessPoolExecutor(processes) as pool:
        jobs = [pool.submit(_load, work, today, share, audited) for share in shares]
        loaded = sum(j.result() for j in jobs)
    with connect() as db:
        db.autocommit = True
        db.execute("ANALYZE")
    print(f"{last - first} households, {loaded} applications in {time.monotonic() - began:.0f} s")
    return loaded
