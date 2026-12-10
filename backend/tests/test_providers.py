"""The agent choices: what this PC has, and the command each one starts."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import devin, providers, settings
from app.main import app

client = TestClient(app)


def test_catalog_lists_the_five_choices():
    res = client.get("/api/providers")
    assert res.status_code == 200
    body = res.json()
    assert [row["key"] for row in body["providers"]] == list(providers.ORDER)
    assert body["current"] in providers.ORDER


def test_agent_choice_is_saved(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(settings, "PATH", tmp_path / "config.json")
    assert client.post("/api/providers/agent", json={"agent": "cursor"}).status_code == 200
    assert settings.agent() == "cursor"
    assert client.post("/api/providers/agent", json={"agent": "nope"}).status_code == 400


def test_devin_key_is_saved_and_never_sent_back(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(settings, "PATH", tmp_path / "config.json")
    res = client.post("/api/providers/devin", json={"key": "apk_user_secret"})
    assert res.status_code == 200
    assert res.json()["devin_key_set"] is True
    assert "apk_user_secret" not in res.text
    assert settings.devin_key() == "apk_user_secret"


def test_claude_keeps_the_prompt_off_the_command_line(monkeypatch):
    monkeypatch.setattr(providers, "find_claude", lambda: r"C:\fake\claude.cmd")
    launch = providers.claude_launch("fix it & then rm -rf everything")
    assert launch.stdin == "fix it & then rm -rf everything"
    assert "rm -rf" not in " ".join(launch.argv)


def test_cursor_runs_without_a_shell(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(providers, "find_cursor", lambda: ["node.exe", "index.js"])
    launch = providers.cursor_launch("add the test", tmp_path)
    assert launch.argv[:2] == ["node.exe", "index.js"]
    assert launch.argv[-1] == "add the test"
    assert launch.stdin == ""


def test_cursor_is_refused_when_it_is_not_installed(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(providers, "find_cursor", lambda: [])
    with pytest.raises(providers.ProviderError) as err:
        providers.cursor_launch("hello", tmp_path)
    assert "Cursor" in str(err.value)


def test_devin_needs_its_key(tmp_path: Path):
    with pytest.raises(providers.ProviderError) as err:
        devin.run_task("do it", tmp_path, tmp_path / "log.txt", "")
    assert "API key" in str(err.value)
