"""Devin runs in its own cloud, so Foreman sends the task and watches it.

Devin works on a copy of the repo inside Devin, not on this PC's files. So the
proof command cannot run here. A Devin run ends as "needs_check" with the pull
request link: you look at the change yourself.

Only the API key leaves this PC, in the Authorization header, over HTTPS.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .providers import ProviderError

API = "https://api.devin.ai/v1"
MAX_BODY = 5 * 1024 * 1024
DONE = frozenset({"blocked", "finished"})
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")

NOTE = (
    "This task comes from Foreman. Work on the repository below, then open a pull request "
    "so a person can check it. Say the outcome in one or two plain sentences first."
)


def _call(key: str, method: str, path: str, body: dict | None = None) -> object:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            raw = answer.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ProviderError(
                "Devin refused the API key. Check it in the Project panel. "
                "Personal keys start with apk_user_."
            ) from None
        if exc.code == 429:
            raise ProviderError("Devin is rate limiting requests. Try again in a minute.") from None
        raise ProviderError(f"Devin answered HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ProviderError(f"Foreman could not reach Devin: {exc}") from None
    if len(raw) > MAX_BODY:
        raise ProviderError("Devin sent an unexpectedly large answer.")
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise ProviderError("Devin sent an answer that is not JSON.") from None


def repo_hint(worktree: Path) -> str:
    """The origin address, with any password taken out, so Devin finds the repo."""
    try:
        done = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(worktree),
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    url = done.stdout.strip()
    if not url or any(char.isspace() for char in url):
        return ""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("https", "http", "ssh") or not parts.hostname:
        return url if re.match(r"^[\w.-]+@[\w.-]+:[\w./-]+$", url) else ""
    host = parts.hostname + (f":{parts.port}" if parts.port else "")
    user = f"{parts.username}@" if parts.scheme == "ssh" and parts.username else ""
    return urllib.parse.urlunsplit((parts.scheme, user + host, parts.path, "", ""))


def prompt_for(prompt: str, worktree: Path) -> str:
    lines = [prompt.strip(), "", "---", NOTE]
    repo = repo_hint(worktree)
    if repo:
        lines.append(f"Repository: {repo}")
    return "\n".join(lines)


def _log(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8", errors="replace") as handle:
        handle.write(text)


def run_task(
    prompt: str,
    worktree: Path,
    log_path: Path,
    key: str,
    watch_s: float = 1200.0,
    poll_s: float = 5.0,
) -> tuple[str, str]:
    """Start one Devin session and watch it. Returns the words and the pull request."""
    if not key:
        raise ProviderError("Add your Devin API key in the Project panel first.")
    title = " ".join(prompt.split())[:80]
    started = _call(key, "POST", "/sessions", {
        "prompt": prompt_for(prompt, worktree),
        "title": title,
        "tags": ["foreman"],
    })
    if not isinstance(started, dict) or not SESSION_RE.match(str(started.get("session_id", ""))):
        raise ProviderError("Devin did not return a session id.")
    session = str(started["session_id"])
    url = str(started.get("url") or "")
    _log(log_path, f"Devin session {session} {url}\n\n")

    deadline = time.monotonic() + watch_s
    seen: set[str] = set()
    texts: list[str] = []
    pr_url = ""
    while time.monotonic() < deadline:
        time.sleep(poll_s)
        detail = _call(key, "GET", f"/sessions/{session}")
        if not isinstance(detail, dict):
            continue
        for message in detail.get("messages") or []:
            if not isinstance(message, dict):
                continue
            event_id = str(message.get("event_id"))
            if event_id in seen:
                continue
            seen.add(event_id)
            words = str(message.get("message") or "").strip()
            if message.get("type") == "devin_message" and words:
                texts.append(words)
                _log(log_path, words + "\n\n")
        pull = detail.get("pull_request")
        if isinstance(pull, dict) and str(pull.get("url", "")).startswith("https://"):
            pr_url = str(pull["url"])
        status = str(detail.get("status_enum") or detail.get("status") or "")
        if status == "expired":
            _log(log_path, "The Devin session expired.\n")
            break
        if status in DONE and texts:
            break
    if not texts:
        _log(log_path, "Devin is still working. Watch it on devin.ai.\n")
    return "\n\n".join(texts), pr_url
