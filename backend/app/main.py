"""Foreman API."""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import gitops, providers, runner, settings, speech
from .db import DATA_DIR, Base, SessionLocal, engine
from .models import Run, Task

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Foreman", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def phone_guard(request: Request, call_next):
    """This PC always gets in. Other devices need phone access and the token."""
    host = request.client.host if request.client else ""
    supplied = request.headers.get("x-foreman-token") or request.query_params.get("token", "")
    ok, why = settings.allowed(host, supplied, settings.load())
    # The page itself is not secret. Every answer with data needs the token.
    if not ok and request.url.path.startswith("/api"):
        return JSONResponse({"detail": why}, status_code=403)
    return await call_next(request)


class NetIn(BaseModel):
    enabled: bool


class TaskIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    intent: str = ""
    repo_path: str = Field(min_length=1, max_length=500)
    check_cmd: str = Field(min_length=1, max_length=500)


class ApproveIn(BaseModel):
    approved_by: str = "you"


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def task_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "intent": task.intent,
        "repo_path": task.repo_path,
        "check_cmd": task.check_cmd,
        "status": task.status,
        "proof": task.proof,
        "branch": task.branch,
        "created_at": task.created_at.isoformat() if task.created_at else None,
    }


def run_dict(run: Run, with_log: bool = False) -> dict:
    data = {
        "id": run.id,
        "task_id": run.task_id,
        "status": run.status,
        "worktree": run.worktree,
        "branch": run.branch,
        "command": run.command,
        "exit_code": run.exit_code,
        "proof": run.proof,
        "approved_by": run.approved_by,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
    }
    if with_log:
        data["log"] = runner.log_tail(run.log_path)
    return data


@app.get("/api/health")
def health() -> dict:
    name = settings.agent()
    return {"ok": True, "agent": name, "label": providers.LABELS[name], "voice": speech.available()}


@app.post("/api/voice")
async def voice(request: Request) -> dict:
    """A recording in, your words out. All of it stays on this PC."""
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "no audio in the request")
    if len(audio) > 25 * 1024 * 1024:
        raise HTTPException(413, "that recording is too long")
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    try:
        text = await run_in_threadpool(speech.transcribe, audio, speech.SUFFIX.get(kind, ".webm"))
    except Exception as exc:  # noqa: BLE001 - tell the page what went wrong
        raise HTTPException(503, f"speech to text failed: {exc}") from exc
    return {"text": text}


@app.get("/api/tasks")
def list_tasks(db: Session = Depends(get_db)) -> list[dict]:
    tasks = db.scalars(select(Task).order_by(Task.id.desc())).all()
    return [task_dict(t) for t in tasks]


@app.post("/api/tasks", status_code=201)
def create_task(body: TaskIn, db: Session = Depends(get_db)) -> dict:
    repo = Path(body.repo_path).expanduser()
    if not gitops.is_repo(repo):
        raise HTTPException(400, f"not a git repository: {repo}")
    task = Task(
        title=body.title.strip(),
        intent=body.intent.strip(),
        repo_path=str(repo),
        check_cmd=body.check_cmd.strip(),
    )
    db.add(task)
    db.commit()
    return task_dict(task)


@app.get("/api/tasks/{task_id}")
def get_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "task not found")
    data = task_dict(task)
    data["runs"] = [run_dict(r) for r in sorted(task.runs, key=lambda r: r.id)]
    return data


@app.post("/api/tasks/{task_id}/run", status_code=201)
def start_run(task_id: int, db: Session = Depends(get_db)) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "task not found")
    if task.status == "running":
        raise HTTPException(409, "this task already has a run in progress")

    repo = Path(task.repo_path)
    if not gitops.is_repo(repo):
        raise HTTPException(400, f"not a git repository: {repo}")

    run = Run(task_id=task.id, status="queued")
    db.add(run)
    db.flush()

    worktree = DATA_DIR / "worktrees" / f"task-{task.id}-run-{run.id}"
    branch = f"foreman/task-{task.id}-run-{run.id}"
    try:
        gitops.add_worktree(repo, worktree, branch, gitops.head_branch(repo))
    except gitops.GitError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc

    run.worktree = str(worktree)
    run.branch = branch
    run.log_path = str(DATA_DIR / "logs" / f"{run.id}.log")
    run.status = "queued"
    task.status = "running"
    db.commit()

    runner.start(task.id, run.id)
    return run_dict(run)


@app.get("/api/runs/{run_id}")
def get_run(run_id: int, log: bool = True, db: Session = Depends(get_db)) -> dict:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run_dict(run, with_log=log)


@app.post("/api/runs/{run_id}/approve")
def approve_run(
    run_id: int, body: ApproveIn, db: Session = Depends(get_db)
) -> dict:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    if run.status != "awaiting_approval":
        raise HTTPException(409, f"run is {run.status}, not awaiting approval")
    task = db.get(Task, run.task_id)
    run.status = "approved"
    run.approved_by = body.approved_by.strip() or "you"
    if task:
        task.status = "done"
    db.commit()
    return {"run": run_dict(run), "task_status": task.status if task else None}


@app.post("/api/runs/{run_id}/reject")
def reject_run(run_id: int, db: Session = Depends(get_db)) -> dict:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    if run.status != "awaiting_approval":
        raise HTTPException(409, f"run is {run.status}, not awaiting approval")
    task = db.get(Task, run.task_id)
    run.status = "rejected"
    if task:
        task.status = "open"
    db.commit()
    return {"run": run_dict(run), "task_status": task.status if task else None}


@app.post("/api/tasks/{task_id}/undo")
def undo_task(task_id: int, db: Session = Depends(get_db)) -> dict:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "task not found")
    if task.status == "running":
        raise HTTPException(409, "stop the run before you undo")

    repo = Path(task.repo_path)
    for run in task.runs:
        if run.worktree and Path(run.worktree).exists():
            gitops.remove_worktree(repo, Path(run.worktree), run.branch)
        run.status = "undone"

    task.status = "open"
    task.proof = ""
    task.branch = ""
    db.commit()
    return task_dict(task)


class SessionIn(BaseModel):
    message: str = Field(min_length=3, max_length=4000)
    repo_path: str = Field(min_length=1, max_length=500)
    check_cmd: str = Field(min_length=1, max_length=500)


@app.post("/api/sessions", status_code=201)
def start_session(body: SessionIn, db: Session = Depends(get_db)) -> dict:
    """One message in, one task and one run started."""
    text = body.message.strip()
    first_line = text.splitlines()[0].strip()
    title = first_line[:120] if len(first_line) >= 3 else text[:120]
    task = create_task(
        TaskIn(
            title=title,
            intent=text,
            repo_path=body.repo_path,
            check_cmd=body.check_cmd,
        ),
        db,
    )
    run = start_run(task["id"], db)
    return {"task": task, "run": run}


class AgentIn(BaseModel):
    agent: str


class DevinKeyIn(BaseModel):
    key: str = Field(default="", max_length=500)


def providers_payload() -> dict:
    return providers.catalog(settings.agent(), bool(settings.devin_key()))


@app.get("/api/providers")
def get_providers() -> dict:
    """The coding agents this PC has, and which one runs now."""
    return providers_payload()


@app.post("/api/providers/agent")
def set_provider(body: AgentIn) -> dict:
    if body.agent not in settings.AGENTS:
        raise HTTPException(400, f"unknown agent: {body.agent}")
    settings.set_agent(body.agent)
    return providers_payload()


@app.post("/api/providers/devin")
def set_devin(body: DevinKeyIn) -> dict:
    """Save the Devin key on this PC. It is never sent back to the page."""
    settings.set_devin_key(body.key)
    return providers_payload()


@app.get("/api/net")
def get_net(request: Request) -> dict:
    conf = settings.load()
    port = request.url.port or 8000
    host = request.client.host if request.client else ""
    return {
        "lan_enabled": bool(conf["lan_enabled"]),
        "token": conf["token"],
        "port": port,
        "url": f"http://{settings.lan_ip()}:{port}/?token={conf['token']}",
        "this_pc": host in settings.LOOPBACK,
    }


@app.post("/api/net")
def set_net(body: NetIn, request: Request) -> dict:
    settings.set_enabled(body.enabled)
    return get_net(request)


@app.get("/api/ledger")
def ledger(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Run).order_by(Run.id.desc())).all()
    out = []
    for run in rows:
        task = run.task
        out.append(
            {
                "run_id": run.id,
                "task": task.title if task else "deleted task",
                "status": run.status,
                "exit_code": run.exit_code,
                "branch": run.branch,
                "approved_by": run.approved_by,
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "ended_at": run.ended_at.isoformat() if run.ended_at else None,
            }
        )
    return out


dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=str(dist), html=True), name="ui")
