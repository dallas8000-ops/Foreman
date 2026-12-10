"""Phone access settings for Foreman.

One small JSON file holds two things: whether the network door is open, and the
token a phone must send. The token is made once and kept.
"""
from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path

from . import providers
from .db import DATA_DIR

PATH = DATA_DIR / "config.json"
LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def load() -> dict:
    data: dict = {"lan_enabled": False, "token": ""}
    if PATH.exists():
        try:
            data.update(json.loads(PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    if not data.get("token"):
        data["token"] = "fmn_" + secrets.token_urlsafe(24)
        save(data)
    return data


def save(data: dict) -> dict:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def token() -> str:
    return str(load()["token"])


def set_enabled(enabled: bool) -> dict:
    data = load()
    data["lan_enabled"] = bool(enabled)
    return save(data)


def lan_ip() -> str:
    """The address other devices on your Wi-Fi can reach."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def allowed(host: str, supplied: str, conf: dict) -> tuple[bool, str]:
    """Say if a request may pass. This PC always may."""
    if host in LOOPBACK:
        return True, "this PC"
    if not conf.get("lan_enabled"):
        return False, "Phone access is off. Turn it on in Foreman on the PC."
    if not supplied or supplied != conf.get("token"):
        return False, "Wrong or missing token."
    return True, "paired device"


AGENTS = providers.ORDER


def agent() -> str:
    """The agent this PC uses. Claude when it is installed, else the demo agent."""
    name = str(load().get("agent") or "").strip()
    if name in AGENTS:
        return name
    return "claude" if providers.find_claude() else "demo"


def set_agent(name: str) -> dict:
    if name not in AGENTS:
        raise ValueError(f"unknown agent: {name}")
    data = load()
    data["agent"] = name
    return save(data)


def devin_key() -> str:
    return str(load().get("devin_key") or "").strip()


def set_devin_key(key: str) -> dict:
    data = load()
    data["devin_key"] = key.strip()
    return save(data)
