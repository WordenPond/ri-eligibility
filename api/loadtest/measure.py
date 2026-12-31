"""How long the system takes to serve what is on record, over HTTP as the browser asks for it."""

import json
import random
import statistics
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

from app import demo
from app.synthetic.generator import generate
from loadtest.office import bearer, connect, jwks, signing_key

TARGET = 1.0  # seconds for a page (ADR 0013)
COUNTING = 3600.0  # seconds a report may take the worker to count (#399)
AT_MOST = 60.0  # seconds before a request is given up
SAMPLES = 12
BUDGET = 20.0  # seconds spent on one page: a slow one is asked for fewer times
JWKS_PORT = 9100
# Cases that weren't moved back, so the figures they are read with were on record at the time.
FIGURES_FROM = "2026-12-01"

# In pg_stat_statements s, with pg_roles r: what the API asked this database, and no other.
THE_APIS = (
    "r.rolname = 'rie_api' "
    "AND s.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())"
)

Ask = tuple[str, str, Any]  # method, path, body


@dataclass(frozen=True)
class Page:
    name: str
    role: str
    ask: Callable[["Sample"], Ask]


class Sample:
    """Ids on record, picked at random, so that no page is asked for twice."""

    def __init__(self) -> None:
        self.random = random.Random(13)  # noqa: S311 (which made-up case to open)
        with connect() as db:
            counted = db.execute("SELECT count(*) FROM application").fetchone()
            self.applications: int = counted[0] if counted else 0
            self.found: dict[str, list[tuple[Any, ...]]] = {
                kind: db.execute(
                    "SELECT a.id, a.applicant_person_id, d.id FROM application a "  # noqa: S608
                    "JOIN LATERAL (SELECT id FROM determination WHERE application_id = a.id "
                    "LIMIT 1) d ON true "
                    f"WHERE a.program = '{program}' AND a.application_date >= '{since}' "
                    "ORDER BY a.id LIMIT 500"
                ).fetchall()
                for kind, program, since in (
                    ("snap", "snap", FIGURES_FROM),
                    ("magi", "magi_medicaid", "2026-11-01"),
                    ("msp", "msp", "2026-11-01"),
                )
            }
            self.staff = [r[0] for r in db.execute("SELECT id FROM staff_member LIMIT 50")]

    def one(self, kind: str) -> dict[str, str]:
        application, person, determination = self.random.choice(self.found[kind])
        return {"a": str(application), "p": str(person), "d": str(determination)}

    def household(self) -> dict[str, Any]:
        homes = generate(self.random.randrange(10**9), date(2026, 12, 3)).households
        home = next(h for h in homes if h.archetype == "two_parents_two_children")
        body = demo.application_of(home, date(2026, 12, 3)).model_dump(mode="json")
        return body | {"submission_key": str(uuid.uuid4())}


def _get(path: str, kind: str = "snap") -> Callable[[Sample], Ask]:
    return lambda s: ("GET", path.format(**s.one(kind)), None)


W, S, A = "eligibility_worker", "supervisor", "auditor"
DAYS = "since=2026-12-01&until=2026-12-28"
# Counted by the ``reports`` worker while the crowds work (#399): how long each takes, and whether
# everyday pages slow down meanwhile. Their pages then read what it kept.
REPORTS = {
    "Report: caseload": f"/v1/reports/caseload?{DAYS}",
    "Report: compliance": f"/v1/reports/compliance?{DAYS}",
    "Report: FNS-366B": "/v1/reports/fns-366b?fiscal_year=2026&quarter=4",
    "Report: performance indicators": "/v1/reports/performance-indicators?year=2026&month=11",
}
PAGES = (
    Page("SNAP applications, newest", W, _get("/v1/snap/applications")),
    Page(
        "SNAP applications not decided, oldest first",
        W,
        _get("/v1/snap/applications?decided=false&oldest_first=true"),
    ),
    Page("SNAP applications, page 1,000", W, _get("/v1/snap/applications?page=1000")),
    Page("MAGI applications", W, _get("/v1/magi/applications")),
    Page("MSP applications", W, _get("/v1/msp/applications")),
    Page("A person's case", W, _get("/v1/people/{p}")),
    Page("A person's history", W, _get("/v1/people/{p}/history")),
    Page("A SNAP application", W, _get("/v2/snap/applications/{a}")),
    Page("Its decisions", W, _get("/v1/snap/applications/{a}/determinations")),
    Page("Its deadlines", W, _get("/v1/snap/applications/{a}/clock")),
    Page("Its records", W, _get("/v1/snap/applications/{a}/records")),
    Page("A MAGI application", W, _get("/v1/magi/applications/{a}", "magi")),
    Page("A decision", W, _get("/v1/determinations/{d}")),
    Page("A decision's notice", W, _get("/v1/determinations/{d}/notice?language=en")),
    Page("Hearings", W, _get("/v1/hearings?application_id={a}")),
    Page("File a SNAP application", W, lambda s: ("POST", "/v1/snap/applications", s.household())),
    Page(
        "Decide a SNAP application",
        W,
        lambda s: ("POST", f"/v1/snap/applications/{s.one('snap')['a']}/determine", None),
    ),
    Page("Who opened a person's records", A, _get("/v1/audit/people/{p}/access-history")),
    Page(
        "A worker's actions",
        S,
        lambda s: (
            "GET",
            f"/v1/supervisor/worker-activity/{s.random.choice(s.staff)}/events?{DAYS}",
            None,
        ),
    ),
    *(Page(name, S, _get(path)) for name, path in REPORTS.items()),
    Page("Supervisor's dashboard", S, _get(f"/v1/supervisor/worker-activity?{DAYS}")),
    Page("Task queues", W, _get("/v1/tasks")),
)
# What workers do at the same time, and how often. Only pages of one case, and the newest list.
MIX = {
    "A person's case": 4,
    "A SNAP application": 4,
    "Its deadlines": 3,
    "A decision": 3,
    "A decision's notice": 1,
    "SNAP applications, newest": 2,
    "File a SNAP application": 1,
    "Decide a SNAP application": 1,
}


@dataclass
class Result:
    page: str
    times: list[float]
    problem: str | None = None  # what was answered instead, if not a page
    statements: float = 0
    in_database: float = 0  # seconds, for one request
    kilobytes: float = 0

    @property
    def middle(self) -> float:
        return statistics.median(self.times)

    @property
    def slowest(self) -> float:
        return max(self.times)


@contextmanager
def sign_ins(work: Path) -> Iterator[None]:
    """Serves the public key that the API checks the load test's sign-ins with."""
    body = json.dumps(jwks(signing_key(work))).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("0.0.0.0", JWKS_PORT), Handler)  # noqa: S104 (its own network)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()


def _statistics(sql: str) -> tuple[Any, ...]:
    with connect() as db:
        db.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
        found = db.execute(sql).fetchone()
    return found or ()


def _forget() -> None:
    _statistics(
        "SELECT pg_stat_statements_reset(0, oid, 0) FROM pg_database "
        "WHERE datname = current_database()"
    )


def _give_up() -> None:
    """Ends what the API is still doing for a request nobody waits for any more."""
    _statistics(
        "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity "
        "WHERE usename = 'rie_api' AND datname = current_database()"
    )
    time.sleep(2)


def _slowest_statements() -> list[list[Any]]:
    with connect() as db:
        rows = db.execute(
            "SELECT calls, round(total_exec_time)::float, "  # noqa: S608
            "left(regexp_replace(query, '\\s+', ' ', "
            "'g'), 220) FROM pg_stat_statements s JOIN pg_roles r ON r.oid = s.userid "
            f"WHERE {THE_APIS} ORDER BY total_exec_time DESC LIMIT 3"
        ).fetchall()
    return [list(r) for r in rows]


def one_at_a_time(
    client: httpx.Client,
    headers: dict[str, dict[str, str]],
    sample: Sample,
    pages: tuple[Page, ...],
) -> tuple[list[Result], dict[str, list[list[Any]]]]:
    results, statements = [], {}
    for page in pages:
        _forget()
        result, size, began = Result(page.name, []), 0, time.monotonic()
        while len(result.times) < SAMPLES and time.monotonic() - began < BUDGET:
            method, path, body = page.ask(sample)
            start = time.perf_counter()
            try:
                response = client.request(method, path, json=body, headers=headers[page.role])
            except httpx.TransportError as exc:
                result.times.append(time.perf_counter() - start)
                result.problem = type(exc).__name__
                break
            result.times.append(time.perf_counter() - start)
            size += len(response.content)
            if response.status_code >= 300:
                result.problem = f"{response.status_code} {response.text[:160]}"
                break
        calls, spent = _statistics(
            "SELECT coalesce(sum(calls), 0)::float, "  # noqa: S608
            "coalesce(sum(total_exec_time), 0)::float "
            "FROM pg_stat_statements s JOIN pg_roles r ON r.oid = s.userid "
            f"WHERE {THE_APIS}"
        )
        n = len(result.times)
        result.statements, result.in_database = calls / n, spent / n / 1000
        result.kilobytes = size / n / 1024
        if result.slowest > TARGET / 4:
            statements[page.name] = _slowest_statements()
        if result.problem:
            _give_up()
        results.append(result)
        print(line(result), flush=True)
    return results, statements


def ask_counts(client: httpx.Client, headers: dict[str, str]) -> dict[str, tuple[str, float]]:
    """Ask for every report to be counted. By name: the request and when it was asked."""
    asked = {}
    for name, path in REPORTS.items():
        made = client.post(path, headers=headers)
        made.raise_for_status()
        asked[name] = (made.json()["id"], time.monotonic())
    return asked


def counts(
    url: str,
    headers: dict[str, str],
    asked: dict[str, tuple[str, float]],
    out: list[dict[str, Any]],
) -> None:
    """Watch, while the crowds work, for the worker to count each report asked for. It counts one
    at a time: ``ready`` is how long after asking, ``took`` how long after the one before."""
    found: dict[str, dict[str, Any]] = {}
    last = min(began for _, began in asked.values())
    with httpx.Client(base_url=url, timeout=AT_MOST) as client:
        while len(found) < len(asked):
            for name, (request, began) in asked.items():
                if name in found:
                    continue
                state = client.get(f"/v1/reports/requests/{request}", headers=headers).json()
                now = time.monotonic()
                if state["state"] != "preparing" or now - began > COUNTING:
                    ready, took, last = now - began, now - last, now
                    found[name] = {
                        "report": name,
                        "ready": ready,
                        "took": took,
                        "state": state["state"],
                    }
                    print(
                        f"{'ok  ' if state['state'] == 'counted' else 'FAIL'} counted "
                        f"{name:<36} ready {ready:7.1f} s  took {took:7.1f} s  {state['state']}",
                        flush=True,
                    )
            time.sleep(0.5)
    out.extend(found[name] for name in REPORTS)


def line(r: Result) -> str:
    return (
        f"{'FAIL' if r.problem else 'ok  ' if r.slowest <= TARGET else 'SLOW'} {r.page:<44} "
        f"n={len(r.times):<3} middle {r.middle:7.3f} s  slowest {r.slowest:7.3f} s  "
        f"database {r.in_database:7.3f} s in {r.statements:7.0f}  {r.kilobytes:8.1f} KB"
        f"{'  ' + r.problem if r.problem else ''}"
    )


def answered(response: httpx.Response) -> str:
    """The status, and for a refusal the reason the API gives with it."""
    status = str(response.status_code)
    if response.status_code < 300:
        return status
    try:
        return f"{status} {response.json()['detail'][0]['type']}"
    except (ValueError, KeyError, IndexError, TypeError):
        return status


def together(
    url: str, headers: dict[str, dict[str, str]], workers: int, seconds: float
) -> dict[str, Any]:
    """This many workers at once, each asking for the next page as soon as it has one."""
    pages = {p.name: p for p in PAGES if p.name in MIX}
    times: dict[str, list[float]] = {name: [] for name in pages}
    failed: dict[str, int] = {}
    lock, until = threading.Lock(), time.monotonic() + seconds

    def work(number: int) -> None:
        sample = Sample()
        sample.random.seed(number)
        with httpx.Client(base_url=url, timeout=AT_MOST) as client:
            while time.monotonic() < until:
                [name] = sample.random.choices(list(MIX), list(MIX.values()))
                method, path, body = pages[name].ask(sample)
                start = time.perf_counter()
                try:
                    status = answered(client.request(method, path, json=body, headers=headers[W]))
                except httpx.TransportError as exc:
                    status = type(exc).__name__
                took = time.perf_counter() - start
                with lock:
                    times[name].append(took)
                    if not status.startswith("2"):
                        failed[f"{name}: {status}"] = failed.get(f"{name}: {status}", 0) + 1

    threads = [threading.Thread(target=partial(work, n)) for n in range(workers)]
    began = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    took, every = time.monotonic() - began, sorted(t for some in times.values() for t in some)
    return {
        "workers": workers,
        "requests": len(every),
        "per_second": round(len(every) / took, 1),
        "middle": round(every[len(every) // 2], 3),
        "p95": round(every[int(len(every) * 0.95)], 3),
        "slowest": round(every[-1], 3),
        "failed": failed,
        "middle_by_page": {n: round(statistics.median(t), 3) for n, t in times.items() if t},
    }


def measure(
    work: Path, url: str, only: list[str], skip: list[str], workers: list[int], seconds: float
) -> dict[str, Any]:
    key, sample = signing_key(work), Sample()
    headers = {
        role: bearer(key, sub, role)
        for role, sub in ((W, "load-worker-0001"), (S, "load-supervisor"), (A, "load-auditor"))
    }
    pages = tuple(p for p in PAGES if not only or any(o in p.name for o in only))
    pages = tuple(p for p in pages if not any(o in p.name for o in skip))
    print(f"{sample.applications} applications", flush=True)
    with sign_ins(work), httpx.Client(base_url=url, timeout=AT_MOST) as client:
        client.get("/v1/snap/applications?page_size=1", headers=headers[W])  # warms it up
        # The worker counts the reports while the crowds work: pages shouldn't slow down.
        counted: list[dict[str, Any]] = []
        watching = threading.Thread(
            target=counts, args=(url, headers[S], ask_counts(client, headers[S]), counted)
        )
        watching.start()
        crowds = []  # first: a page that is given up leaves the API working on it for a while
        for n in workers:
            crowds.append(together(url, headers, n, seconds))
            print(json.dumps(crowds[-1]), flush=True)
        watching.join()
        results, statements = one_at_a_time(client, headers, sample, pages)
    out = {
        "applications": sample.applications,
        "counted": counted,
        "pages": [asdict(r) for r in results],
        "statements": statements,
        "together": crowds,
    }
    name = f"results-{sample.applications}{'-' + only[0].replace(' ', '-') if only else ''}.json"
    (work / name).write_text(json.dumps(out, indent=1))
    return out
