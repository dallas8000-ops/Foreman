"""Git worktree helpers. One worktree per run, so runs never touch your checkout."""
from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    """A git command failed."""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if check and proc.returncode != 0:
        raise GitError((proc.stderr or proc.stdout).strip() or "git failed")
    return proc


def is_repo(path: Path) -> bool:
    """True only when the path is the root of a git working tree."""
    if not path.is_dir():
        return False
    proc = git(path, "rev-parse", "--show-toplevel", check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        return False
    try:
        return Path(proc.stdout.strip()).resolve() == path.resolve()
    except OSError:
        return False


def head_branch(repo: Path) -> str:
    proc = git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    return proc.stdout.strip() or "HEAD"


def add_worktree(repo: Path, worktree: Path, branch: str, base: str) -> None:
    if worktree.exists():
        raise GitError(f"worktree path already exists: {worktree}")
    worktree.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "-B", branch, str(worktree), base)


def remove_worktree(repo: Path, worktree: Path, branch: str) -> None:
    git(repo, "worktree", "remove", "--force", str(worktree), check=False)
    git(repo, "worktree", "prune", check=False)
    git(repo, "branch", "-D", branch, check=False)


def changes(worktree: Path) -> str:
    """Plain text list of what the run changed."""
    status = git(worktree, "status", "--porcelain", check=False).stdout.strip()
    if not status:
        return "no file changes"
    has_commit = (
        git(worktree, "rev-parse", "--verify", "HEAD", check=False).returncode == 0
    )
    if has_commit:
        diff = git(worktree, "diff", "--stat", "HEAD", check=False).stdout.strip()
        if diff:
            return f"{status}\n\n{diff}"
    return status
