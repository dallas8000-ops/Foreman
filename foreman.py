"""Start Foreman as one app: the server plus a Windows window."""

import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

import uvicorn  # noqa: E402

from app.db import DATA_DIR  # noqa: E402
from app.main import app  # noqa: E402

PORT = int(os.environ.get("FOREMAN_PORT", "8000"))
URL = f"http://127.0.0.1:{PORT}/"
EDGE = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)


def find_edge() -> Path | None:
    """Return the Edge program, if this PC has it."""
    return next((path for path in EDGE if path.exists()), None)


def open_window() -> None:
    """Open the page as its own window, not as a browser tab."""
    edge = find_edge()
    if edge is None:
        webbrowser.open(URL)
        return
    subprocess.Popen(
        [
            str(edge),
            f"--app={URL}",
            f"--user-data-dir={DATA_DIR / 'window'}",
            "--window-size=1180,900",
        ]
    )


def port_open() -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


def wait_for_server(seconds: float = 10.0) -> bool:
    """Wait until the port answers, so the window never opens on an empty page."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if port_open():
            return True
        time.sleep(0.1)
    return False


def main() -> None:
    # The port answers this PC at once. Other devices get a token check.
    server = uvicorn.Server(
        uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()

    if not wait_for_server():
        print(f"Foreman did not answer on {URL}")
        sys.exit(1)

    open_window()
    print(f"Foreman is running at {URL}")
    print("Close this window to stop it.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.should_exit = True


if __name__ == "__main__":
    main()
