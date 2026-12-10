"""Voice input: the door, the size limit and the short recording."""
from fastapi.testclient import TestClient

from app import speech
from app.main import app

client = TestClient(app)


def test_empty_recording_is_refused():
    res = client.post("/api/voice", content=b"", headers={"content-type": "audio/webm"})
    assert res.status_code == 400


def test_too_long_recording_is_refused():
    res = client.post(
        "/api/voice",
        content=b"x" * (26 * 1024 * 1024),
        headers={"content-type": "audio/webm"},
    )
    assert res.status_code == 413


def test_short_recording_gives_no_text_and_no_model_load():
    assert speech.transcribe(b"x" * 100) == ""
    assert speech._MODEL is None
