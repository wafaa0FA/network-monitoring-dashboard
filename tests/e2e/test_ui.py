"""Browser suite (gated by NETMON_E2E=1). Starts the dashboard on loopback with a temporary database and no
background scheduler, registers a loopback TCP target through the API, runs a check, and verifies the page.

Run:  $env:NETMON_E2E="1"; python -m pytest tests/e2e -q
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
PORT = 8201
pytestmark = pytest.mark.skipif(os.environ.get("NETMON_E2E") != "1", reason="set NETMON_E2E=1 to run the browser suite")


@pytest.fixture(scope="module")
def target_port():
    # a loopback TCP listener that stays open for the duration of the suite
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    yield srv.getsockname()[1]
    srv.close()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db = tmp_path_factory.mktemp("netmon") / "netmon.db"
    env = {**os.environ, "NETMON_DB": str(db), "NETMON_SCHEDULER": "0"}
    proc = subprocess.Popen([sys.executable, "-m", "netmon", "--host", "127.0.0.1", "--port", str(PORT)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=0.5)
                break
            except OSError:
                time.sleep(0.2)
        yield f"http://127.0.0.1:{PORT}"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_dashboard_shows_checked_loopback_target(server, target_port):
    from playwright.sync_api import sync_playwright

    api = httpx.Client(base_url=server, timeout=20)
    r = api.post("/api/devices", json={"name": "loopback-tcp", "host": "127.0.0.1", "check_type": "tcp",
                                       "port": target_port, "category": "server"})
    assert r.status_code in (200, 201), r.text
    assert api.post("/api/check-all").status_code == 200

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server)
        page.wait_for_selector("#devs tr.row")
        assert "loopback-tcp" in page.inner_text("#devs")
        assert "private/loopback only" in page.inner_text("#scope")
        page.click("tr.row:has-text('loopback-tcp')")
        page.wait_for_selector("#detail:not([hidden]) #chart svg")
        assert "latency history" in page.text_content("#dtitle").lower()
        page.set_viewport_size({"width": 375, "height": 800})
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        browser.close()
        assert errors == []
