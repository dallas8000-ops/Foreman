"""Run one agent in one worktree, then run the task check.

The agent command comes from FOREMAN_AGENT_CMD. Use {prompt} where the task text
goes, for example:  claude -p "{prompt}"   or   codex exec "{prompt}"

If FOREMAN_AGENT_CMD is empty, a small demo agent runs instead. It writes one
file so you can test the whole flow without an agent installed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from . import devin, providers, settings
from .db import DATA_DIR, SessionLocal
from .models import Run, Task, now

AGENT_CMD = os.environ.get("FOREMAN_AGENT_CMD", "").strip()
DEMO_FILE = DATA_DIR / "demo_agent.py"
LOG_DIR = DATA_DIR / "logs"

DEMO_CODE = '''"""Foreman demo agent. Writes one file so the check gate can pass."""
import pathlib

pathlib.Path(".foreman-demo.txt").write_text("demo agent ran\\n", encoding="utf-8")
'''


def agent_command(prompt: str) -> str:
    if AGENT_CMD:
        return AGENT_CMD.replace("{prompt}", prompt)
    if not DEMO_FILE.exists():
        DEMO_FILE.write_text(DEMO_CODE, encoding="utf-8")
    return f'"{sys.executable}" "{DEMO_FILE}"'


def prompt_for(task: Task) -> str:
    return (
        f"Task: {task.title}\n\n"
        f"{task.intent}\n\n"
        "Make the smallest change in this worktree. "
        f"This command must pass when you are done: {task.check_cmd}"
    )


def _run_local(name: str, prompt: str, worktree: Path, log_path: Path) -> int:
    """Run one agent turn in the worktree. Returns its exit code."""
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        if name == "claude":
            launch = providers.claude_launch(prompt)
        elif name == "cursor":
            launch = providers.cursor_launch(prompt, worktree)
        else:
            # "custom" and "demo" are one command line, run through the shell.
            cmd = agent_command(prompt)
            log.write(f"$ {cmd}\n\n")
            log.flush()
            return subprocess.run(
                cmd,
                shell=True,
                cwd=str(worktree),
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
            ).returncode

        log.write("$ " + " ".join(launch.argv) + "\n\n")
        log.flush()
        return subprocess.run(
            launch.argv,
            cwd=str(worktree),
            input=launch.stdin or None,
            stdin=None if launch.stdin else subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
        ).returncode


def _run_devin(db, task: Task, run: Run, prompt: str, worktree: Path, log_path: Path) -> None:
    """Devin works in its own cloud, so no proof command can run here."""
    try:
        text, pr_url = devin.run_task(prompt, worktree, log_path, settings.devin_key())
    except providers.ProviderError as exc:
        _finish(db, task, run, "failed", str(exc))
        return

    run.exit_code = 0
    proof = text or "Devin did not say anything yet."
    if pr_url:
        proof += "\n\n" + f"Pull request: {pr_url}"
    proof += ("\n\n" + "No proof command ran: Devin works in its own cloud. "
              "Check the change yourself.")
    _finish(db, task, run, "needs_check", proof)


def start(task_id: int, run_id: int) -> None:
    threading.Thread(target=_execute, args=(task_id, run_id), daemon=True).start()


def _finish(db, task: Task, run: Run, status: str, note: str | None) -> None:
    run.status = status
    run.ended_at = now()
    task.status = status
    if note:
        run.proof = f"{run.proof}\n{note}".strip()
        task.proof = run.proof
    db.commit()


def _execute(task_id: int, run_id: int) -> None:
    db = SessionLocal()
    task: Task | None = None
    run: Run | None = None
    try:
        task = db.get(Task, task_id)
        run = db.get(Run, run_id)
        if task is None or run is None:
            return

        worktree = Path(run.worktree)
        log_path = Path(run.log_path)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        name = settings.agent()
        prompt = prompt_for(task)

        run.command = f"{providers.LABELS[name]}: {task.title}"
        run.status = "running"
        db.commit()

        if name in providers.CLOUD:
            _run_devin(db, task, run, prompt, worktree, log_path)
            return

        try:
            code = _run_local(name, prompt, worktree, log_path)
        except providers.ProviderError as exc:
            _finish(db, task, run, "failed", str(exc))
            return
        run.exit_code = code

        if code != 0:
            _finish(db, task, run, "failed", f"agent exited with code {code}")
            return

        check = subprocess.run(
            task.check_cmd,
            shell=True,
            cwd=str(worktree),
            capture_output=True,
            text=True,
            timeout=1800,
        )
        with log_path.open("a", encoding="utf-8", errors="replace") as log:
            log.write(f"\n$ {task.check_cmd}\n{check.stdout}{check.stderr}\n")

        if check.returncode != 0:
            _finish(db, task, run, "failed", f"check failed: {task.check_cmd}")
            return

        from . import gitops

        proof = f"check passed: {task.check_cmd}\n\n{gitops.changes(worktree)}"
        run.proof = proof
        task.proof = proof
        task.branch = run.branch
        _finish(db, task, run, "awaiting_approval", None)

    except Exception as exc:  # noqa: BLE001 - record any failure on the run
        db.rollback()
        if task is not None and run is not None:
            _finish(db, task, run, "failed", f"runner error: {exc}")
    finally:
        db.close()


def log_tail(path: str, limit: int = 12000) -> str:
    if not path:
        return ""
    log_file = Path(path)
    if not log_file.exists():
        return ""
    text = log_file.read_text(encoding="utf-8", errors="replace")
    return text[-limit:]
