"""Running several copies (#411, docs/architecture/scaling.md): what the Kubernetes manifests
promise, whom web believes about a user's address, and the check that users notice nothing."""

import importlib.util
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "deploy" / "k8s" / "base"

# PostgreSQL's own default, 3 of them kept for its superuser; and what we leave for migrations,
# batch jobs and people looking into something.
MAX_CONNECTIONS, SUPERUSER, JOBS = 100, 3, 15


def _all(folder: Path = BASE) -> list[dict[str, Any]]:
    return [
        part
        for path in sorted(folder.glob("*.yaml"))
        if path.name != "kustomization.yaml"
        for part in yaml.safe_load_all(path.read_text())
    ]


def _one(kind: str, name: str) -> dict[str, Any]:
    (found,) = [
        p for p in _all() if p["kind"] == kind and p["metadata"]["name"] == name
    ]
    return found


def _settings(name: str) -> dict[str, str]:
    kustomization = yaml.safe_load((BASE / "kustomization.yaml").read_text())
    (found,) = [m for m in kustomization["configMapGenerator"] if m["name"] == name]
    return dict(line.split("=", 1) for line in found["literals"])


def test_the_most_copies_fit_the_database() -> None:
    api = _settings("api")
    each = 1 + sum(
        int(api[name]) for name in ("DB_POOL_SIZE", "DB_MAX_OVERFLOW", "AUDIT_POOL_SIZE")
    )
    most = _one("HorizontalPodAutoscaler", "api")["spec"]["maxReplicas"]
    # Twice as many while a new version starts: the old copies finish what they were asked.
    assert each * most * 2 <= MAX_CONNECTIONS - SUPERUSER - JOBS
    (container,) = _one("Deployment", "api")["spec"]["template"]["spec"]["containers"]
    assert not [a for a in container["args"] if a.startswith("--workers")]


@pytest.mark.parametrize("name", ["api", "web"])
def test_a_copy_can_be_stopped_added_and_replaced(name: str) -> None:
    deployment = _one("Deployment", name)["spec"]
    assert "replicas" not in deployment  # or each deploy would undo the autoscaler's number
    assert deployment["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    pod = deployment["template"]["spec"]
    (container,) = pod["containers"]
    assert {"livenessProbe", "readinessProbe"} <= container.keys()
    assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert container["resources"].keys() == {"requests", "limits"}
    assert container["lifecycle"]["preStop"]["sleep"]["seconds"] >= 15
    finishing = pod["terminationGracePeriodSeconds"]
    assert finishing >= container["lifecycle"]["preStop"]["sleep"]["seconds"] + 60
    assert _one("HorizontalPodAutoscaler", name)["spec"]["minReplicas"] >= 2
    assert _one("PodDisruptionBudget", name)["spec"]["minAvailable"] == 1


def test_every_container_is_locked_down() -> None:
    pods = [p for p in _all() if p["kind"] in {"Deployment", "Job"}]
    assert len(pods) == 3
    for part in pods:
        pod = part["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        assert pod["securityContext"]["runAsNonRoot"] is True
        for container in pod["containers"]:
            assert container["securityContext"] == {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            }


def test_only_web_reaches_the_api() -> None:
    policies = {p["metadata"]["name"]: p["spec"] for p in _all() if p["kind"] == "NetworkPolicy"}
    assert policies["nobody-by-default"] == {"podSelector": {}, "policyTypes": ["Ingress"]}
    (rule,) = policies["only-web-reaches-the-api"]["ingress"]
    assert rule["from"] == [{"podSelector": {"matchLabels": {"app": "web"}}}]
    services = [p["spec"] for p in _all() if p["kind"] == "Service"]
    assert all(s.get("type", "ClusterIP") == "ClusterIP" for s in services)


def test_no_secret_is_in_the_manifests() -> None:
    assert not [p for p in _all() + _all(BASE.parent / "local") if p["kind"] == "Secret"]
    # Only the migrations get the owner's database password.
    holders = [
        p["metadata"]["name"]
        for p in _all()
        if p["kind"] in {"Deployment", "Job"}
        for c in p["spec"]["template"]["spec"]["containers"]
        for source in c["envFrom"]
        if source.get("secretRef", {}).get("name") == "migrate"
    ]
    assert holders == ["migrate"]


def _directives(proxies: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "frontend" / "nginx" / "16-trusted-proxies.envsh"
    return subprocess.run(
        ["sh", "-c", f'. "{script}"; printf %s "$REAL_IP_DIRECTIVES"'],
        env={"PATH": os.environ["PATH"], "TRUSTED_PROXIES": proxies},
        capture_output=True,
        text=True,
        check=False,
    )


def test_web_believes_only_the_load_balancers_it_is_told_of() -> None:
    assert _directives("").stdout == ""
    assert _directives("10.0.0.7 fd00::/8").stdout == (
        "set_real_ip_from 10.0.0.7; set_real_ip_from fd00::/8; "
        "real_ip_header X-Forwarded-For; real_ip_recursive on;"
    )


@pytest.mark.parametrize("wrong", ["0.0.0.0/0", "::/0", "balancer", "10.0.0.7;", "10.0.0.7 all"])
def test_web_does_not_start_when_it_would_believe_anyone(wrong: str) -> None:
    refused = _directives(wrong)
    assert refused.returncode == 1
    assert "is not an address" in refused.stderr


def test_web_gets_no_requests_until_it_can_reach_the_api() -> None:
    """The network policy lets a new copy through only a moment after it starts."""
    [web] = _one("Deployment", "web")["spec"]["template"]["spec"]["containers"]
    assert web["startupProbe"]["httpGet"]["path"] == "/api/healthz"
    # Later the API may be down, and web still has to say so.
    assert web["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert web["readinessProbe"]["httpGet"]["path"] == "/healthz"


def _steady() -> ModuleType:
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("steady", ROOT / "scripts" / "steady.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def site() -> Iterator[tuple[str, dict[str, bool]]]:
    """A web site that answers as the API does, until told to fail."""
    state = {"failing": False}

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            right = 404 if self.command == "POST" else 200
            self.send_response(502 if state["failing"] else right)
            self.end_headers()

        do_GET = do_POST = _answer

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", state
    server.shutdown()


def test_steady_counts_every_request_that_failed(site: tuple[str, dict[str, bool]]) -> None:
    steady, (base, state) = _steady(), site

    def nothing() -> int:
        return 0

    def sign_in() -> list[str]:
        return ["t"]

    count, wrong, ended = steady.steady(base, sign_in, 4, 0.2, nothing)
    assert (count > 4, wrong, ended) == (True, {}, 0)

    def fails() -> int:
        state["failing"] = True
        return 3

    count, wrong, ended = steady.steady(base, sign_in, 4, 0.2, fails)
    assert ended == 3
    assert 0 < sum(wrong.values()) < count
    assert all(said.endswith(": 502") for said in wrong)
    assert steady.ask("http://127.0.0.1:1", "t", "GET", "/") == "ConnectionRefusedError"


def test_steady_signs_in_again_before_a_token_ends(site: tuple[str, dict[str, bool]]) -> None:
    """A change can take longer than a token is good for, and a sign-in that fails counts."""
    steady, (base, _) = _steady(), site
    asked: list[int] = []

    def sign_in() -> list[str]:
        asked.append(1)
        if len(asked) == 3:
            raise SystemExit("refused")
        return [f"t{len(asked)}"]

    seen: set[str] = set()
    ask = steady.ask

    def watched(base: str, token: str, method: str, path: str) -> str:
        seen.add(token)
        return str(ask(base, token, method, path))

    steady.ask = watched
    _, wrong, _ = steady.steady(base, sign_in, 2, 0.4, lambda: 0, again=0.1)
    assert {"t1", "t2", "t4"} <= seen
    assert wrong == {"signing in: refused": 1}


@pytest.mark.parametrize(
    ("config", "log"),
    [
        ("deploy/compose/edge.conf", "without_api_path"),
        ("frontend/nginx/default.conf.template", "api_without_path"),
    ],
)
def test_no_log_in_front_of_the_api_holds_its_paths(config: str, log: str) -> None:
    """A path can hold the random key of an application draft."""
    text = (ROOT / config).read_text()
    [written] = re.findall(rf"log_format {log} ([^;]+);", text)
    assert "$request_method" in written
    assert not re.search(r"\$(request|request_uri|uri|http_referer)\b", written)
    used = re.findall(r"access_log /var/log/nginx/access\.log (\w+);", text)
    assert used == [log]
