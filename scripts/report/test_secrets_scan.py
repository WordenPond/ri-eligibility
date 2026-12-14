"""`make secrets-scan` must never pass without having scanned anything (#134).

Docker and git are stand-ins here: the tests run in a container that has neither.
"""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "secrets-scan.sh"
WORKTREE = "/work/main/.claude/worktrees/one"
GIT_DIR = "/work/main/.git"


def scan(
    tmp_path: Path, output: str, code: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the script with a gitleaks that prints `output`; also return docker's arguments."""
    (tmp_path / "output").write_text(output)
    stand_ins = {
        "git": 'case "$*" in '
        f"*--show-toplevel) echo {WORKTREE};; *--git-common-dir) echo {GIT_DIR};; esac",
        "docker": f'printf "%s\\n" "$@" > {tmp_path}/args; cat {tmp_path}/output >&2; exit {code}',
    }
    for name, body in stand_ins.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / name).chmod(0o755)
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result, (tmp_path / "args").read_text().splitlines()


@pytest.mark.parametrize("commits", ["1", "10", "156"])
def test_passes_when_commits_were_scanned(tmp_path: Path, commits: str) -> None:
    result, _ = scan(tmp_path, f"INF {commits} commits scanned.\nINF no leaks found\n")
    assert result.returncode == 0
    assert "no leaks found" in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    "output", ["INF 0 commits scanned.\nINF no leaks found\n", "INF no leaks found\n", ""]
)
def test_fails_when_nothing_was_scanned(tmp_path: Path, output: str) -> None:
    result, _ = scan(tmp_path, output)
    assert result.returncode == 1
    assert "No commits were scanned" in result.stderr


def test_a_leak_or_a_gitleaks_failure_keeps_its_exit_code(tmp_path: Path) -> None:
    result, _ = scan(tmp_path, "INF 3 commits scanned.\nWRN leaks found: 1\n", code=3)
    assert result.returncode == 3
    assert "leaks found: 1" in result.stdout


def test_mounts_the_worktree_and_the_shared_git_folder_read_only(tmp_path: Path) -> None:
    _, args = scan(tmp_path, "INF 1 commits scanned.\n")
    mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
    assert mounts == [f"{WORKTREE}:{WORKTREE}:ro", f"{GIT_DIR}:{GIT_DIR}:ro"]
    assert args[args.index("git") + 1] == WORKTREE
    assert "--redact" in args
