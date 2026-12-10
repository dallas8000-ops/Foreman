"""End-to-end tests: create a task, run the demo agent, pass the check, approve, undo."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import settings
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def demo_agent(monkeypatch):
    """The built-in demo agent keeps these tests offline and fast."""
    monkeypatch.setattr(settings, "agent", lambda: "demo")

CHECK_CODE = (
    "import pathlib, sys\n"
    "sys.exit(0 if pathlib.Path('.foreman-demo.txt').exists() else 1)\n"
)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("test repo\n", encoding="utf-8")
    (path / "check.py").write_text(CHECK_CODE, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True
    )
    return path


def make_task(repo: Path, check: str, title: str = "demo task") -> dict:
    res = client.post(
        "/api/tasks",
        json={
            "title": title,
            "intent": "add the demo file",
            "repo_path": str(repo),
            "check_cmd": check,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def wait_for_run(run_id: int, seconds: float = 30.0) -> dict:
    deadline = time.time() + seconds
    run = client.get(f"/api/runs/{run_id}").json()
    while time.time() < deadline:
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.2)
        run = client.get(f"/api/runs/{run_id}").json()
    raise AssertionError(f"run did not finish: {run}")


def test_task_needs_a_check_command(repo: Path) -> None:
    res = client.post(
        "/api/tasks",
        json={"title": "no proof", "intent": "", "repo_path": str(repo), "check_cmd": ""},
    )
    assert res.status_code == 422


def test_task_needs_a_git_repo(tmp_path: Path) -> None:
    res = client.post(
        "/api/tasks",
        json={
            "title": "not a repo",
            "intent": "",
            "repo_path": str(tmp_path),
            "check_cmd": "true",
        },
    )
    assert res.status_code == 400


def test_run_passes_check_and_waits_for_approval(repo: Path) -> None:
    task = make_task(repo, f'"{sys.executable}" check.py')
    run = client.post(f"/api/tasks/{task['id']}/run").json()
    run = wait_for_run(run["id"])

    assert run["status"] == "awaiting_approval", run
    assert "check passed" in run["proof"]
    assert (Path(run["worktree"]) / ".foreman-demo.txt").exists()

    approved = client.post(
        f"/api/runs/{run['id']}/approve", json={"approved_by": "tester"}
    ).json()
    assert approved["task_status"] == "done"

    undone = client.post(f"/api/tasks/{task['id']}/undo").json()
    assert undone["status"] == "open"
    assert not Path(run["worktree"]).exists()


def test_failed_check_blocks_the_task(repo: Path) -> None:
    task = make_task(repo, f'"{sys.executable}" missing_check.py', title="bad check")
    run = client.post(f"/api/tasks/{task['id']}/run").json()
    run = wait_for_run(run["id"])

    assert run["status"] == "failed"
    assert "check failed" in run["proof"]
