"""Phone access: the door, the token and the address."""
from fastapi.testclient import TestClient

from app import settings
from app.main import app

client = TestClient(app)


def test_this_pc_always_gets_in():
    ok, _ = settings.allowed("127.0.0.1", "", {"lan_enabled": False, "token": "x"})
    assert ok


def test_other_devices_need_the_token():
    conf = {"lan_enabled": False, "token": "abc"}
    ok, why = settings.allowed("192.168.1.50", "abc", conf)
    assert not ok
    assert "off" in why

    conf["lan_enabled"] = True
    ok, _ = settings.allowed("192.168.1.50", "wrong", conf)
    assert not ok
    ok, _ = settings.allowed("192.168.1.50", "abc", conf)
    assert ok


def test_net_toggle_gives_a_link_with_the_token():
    on = client.post("/api/net", json={"enabled": True}).json()
    assert on["lan_enabled"] is True
    assert on["url"].startswith("http://")
    assert on["token"] in on["url"]

    off = client.post("/api/net", json={"enabled": False}).json()
    assert off["lan_enabled"] is False
    assert off["token"] and off["token"] in off["url"]
