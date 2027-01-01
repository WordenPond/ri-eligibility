#!/usr/bin/env python3
"""Ask a running deployment for pages without a pause while a command changes it, and fail if any
request does (#411). Stdlib only; SYNTHETIC test users only, as scripts/smoke.sh.

    scripts/steady.py http://localhost:8080 --user worker1 -- docker compose ... restart api

Requests go on for a few seconds before and after the command. Each has a connection of its own, as
from another browser. One is a POST, which nothing between here and the API may send twice.
"""

import argparse
import collections
import http.client
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oidc_login

# A token is good for 5 minutes (keycloak/ri-eligibility-realm.json), and a change can take longer.
SIGN_IN_AGAIN = 120.0
NOBODY = "00000000-0000-4000-8000-000000000099"
# Method, path and the right answer. The list reads the database and writes to the audit log.
ASKED = (
    ("GET", "/", 200),
    ("GET", "/api/readyz", 200),
    ("GET", "/api/v1/snap/applications?page_size=5", 200),
    ("POST", f"/api/v1/determinations/{NOBODY}/replay", 404),
)


def ask(base: str, token: str, method: str, path: str) -> str:
    """The status, or what went wrong."""
    url = urllib.parse.urlsplit(base)
    connection = http.client.HTTPConnection(str(url.hostname), url.port, timeout=60)
    try:
        connection.request(method, path, headers={"Authorization": f"Bearer {token}"})
        answer = connection.getresponse()
        answer.read()
        return str(answer.status)
    except (OSError, http.client.HTTPException) as error:
        return type(error).__name__
    finally:
        connection.close()


def steady(
    base: str,
    sign_in: Callable[[], list[str]],
    threads: int,
    around: float,
    change: Callable[[], int],
    again: float = SIGN_IN_AGAIN,
) -> tuple[int, dict[str, int], int]:
    """Requests asked, those with a wrong answer by what it was, and how the command ended. Users
    sign in again every ``again`` seconds, and that has to work meanwhile too."""
    stop, lock = threading.Event(), threading.Lock()
    tokens = sign_in()
    count, wrong = 0, collections.Counter[str]()

    def work(number: int) -> None:
        nonlocal count
        turn = number
        while not stop.is_set():
            method, path, right = ASKED[turn % len(ASKED)]
            got = ask(base, tokens[turn % len(tokens)], method, path)
            turn += 1
            with lock:
                count += 1
                if got != str(right):
                    wrong[f"{method} {path}: {got}"] += 1

    def renew() -> None:
        nonlocal count, tokens
        while not stop.wait(again):
            try:
                tokens = sign_in()
                failed = ""
            except (OSError, http.client.HTTPException, SystemExit) as error:
                failed = f"signing in: {error}"
            with lock:
                count += 1
                if failed:
                    wrong[failed] += 1

    working = [threading.Thread(target=work, args=(n,)) for n in range(threads)]
    working.append(threading.Thread(target=renew))
    for thread in working:
        thread.start()
    time.sleep(around)
    ended = change()
    time.sleep(around)
    stop.set()
    for thread in working:
        thread.join()
    return count, dict(wrong), ended


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("--user", action="append", required=True)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--around", type=float, default=5, help="seconds before and after")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args(argv)
    base = args.base.rstrip("/")

    def sign_in() -> list[str]:
        return [
            oidc_login.login(
                f"{base}/auth/realms/ri-eligibility",
                f"{base}/",
                user,
                os.environ["DEPLOY_TEST_USER_PASSWORD"],
                os.environ["DEPLOY_TEST_OTP_SECRET"],
            )
            for user in args.user
        ]

    count, wrong, ended = steady(
        base,
        sign_in,
        args.threads,
        args.around,
        lambda: subprocess.run(args.command, check=False).returncode,
    )
    if ended:
        print(f"✗ the command failed ({ended})", file=sys.stderr)
        return 1
    if wrong or not count:
        print(f"✗ {sum(wrong.values())} of {count} requests failed: {wrong}", file=sys.stderr)
        return 1
    print(f"✓ all {count} requests were answered while it changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
