"""Which coding agent Foreman runs, and the exact command that starts it.

The agent works in its own git worktree. Your proof command decides if the work
counts. The agent never gets a say in that.

No shell is used for the built-in agents, so the prompt can hold any text.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

# Windows command lines stop at 32,767 characters. Leave room for flags and paths.
MAX_PROMPT = 24_000

LABELS = {
    "claude": "Claude Code",
    "cursor": "Cursor",
    "devin": "Devin",
    "custom": "Your command",
    "demo": "Demo agent",
}
ORDER = ("claude", "cursor", "devin", "custom", "demo")
CLOUD = frozenset({"devin"})

_VERSION_RE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})(?:-\d{2}-\d{2}-\d{2})?-[a-f0-9]+$")


class ProviderError(RuntimeError):
    """The chosen agent cannot start. The message says what to fix."""


@dataclass(frozen=True)
class Launch:
    """How to start one agent turn without a shell."""

    argv: list[str]
    stdin: str = ""


def find_claude() -> str:
    """Path to Claude Code, or an empty string."""
    return shutil.which("claude") or ""


def find_cursor() -> list[str]:
    """The argv prefix that runs Cursor's agent without going through cmd.exe."""
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", "")) / "cursor-agent"
        versions = root / "versions"
        found = []
        if versions.is_dir():
            for folder in versions.iterdir():
                match = _VERSION_RE.match(folder.name)
                if match and (folder / "node.exe").exists() and (folder / "index.js").exists():
                    found.append((tuple(int(match[group]) for group in (1, 2, 3)), folder))
        if found:
            newest = max(found, key=lambda item: item[0])[1]
            return [str(newest / "node.exe"), str(newest / "index.js")]
        if (root / "node.exe").exists() and (root / "index.js").exists():
            return [str(root / "node.exe"), str(root / "index.js")]
        return []
    exe = shutil.which("cursor-agent") or shutil.which("agent")
    return [exe] if exe else []


def claude_launch(prompt: str) -> Launch:
    exe = find_claude()
    if not exe:
        raise ProviderError(
            "Claude Code is not installed. Run 'npm install -g @anthropic-ai/claude-code', "
            "then run 'claude' once to sign in."
        )
    # The prompt goes over stdin: only fixed flags are on the command line.
    return Launch(
        argv=[exe, "-p", "--output-format", "text", "--permission-mode", "acceptEdits"],
        stdin=prompt,
    )


def cursor_launch(prompt: str, worktree: Path) -> Launch:
    base = find_cursor()
    if not base:
        raise ProviderError(
            "Cursor's agent is not installed. In PowerShell run "
            "irm 'https://cursor.com/install?win32=true' | iex, then 'agent login' once."
        )
    if len(prompt) > MAX_PROMPT:
        raise ProviderError(
            f"That instruction is too long for Cursor ({len(prompt):,} characters; "
            f"limit {MAX_PROMPT:,}). Shorten it."
        )
    return Launch(
        argv=[
            *base,
            "-p",
            "--output-format",
            "text",
            "--trust",
            "--force",
            "--workspace",
            str(worktree),
            "--",
            prompt,
        ]
    )


def catalog(current: str, devin_key_set: bool) -> dict:
    """What each choice needs, and whether this PC has it yet."""
    claude, cursor = find_claude(), find_cursor()
    rows = {
        "claude": (bool(claude), claude or "Not installed. See the README."),
        "cursor": (bool(cursor), cursor[1] if cursor else "Not installed. See the README."),
        "devin": (
            devin_key_set,
            "Key saved on this PC." if devin_key_set else "Add your Devin API key below.",
        ),
        "custom": (bool(os.environ.get("FOREMAN_AGENT_CMD", "").strip()),
                   "Set FOREMAN_AGENT_CMD before you start Foreman."),
        "demo": (True, "Writes one file, so you can test the flow."),
    }
    return {
        "current": current,
        "devin_key_set": devin_key_set,
        "providers": [
            {
                "key": name,
                "label": LABELS[name],
                "kind": "cloud" if name in CLOUD else "local",
                "ready": rows[name][0],
                "note": rows[name][1],
            }
            for name in ORDER
        ],
    }
