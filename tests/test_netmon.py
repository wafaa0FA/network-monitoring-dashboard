import socket
import threading

import pytest
from fastapi.testclient import TestClient

from netmon.app import create_app
from netmon.engine import check_device, device_status, p95, run_all, stats
from netmon.probes import ProbeResult, SystemProber, parse_ping
from netmon.report import build_report, prometheus_text, to_markdown
from netmon.scope import ScopeError, validate_host
from netmon.store import Store


class FakeProber:
    """Scripted prober: a queue of results per host."""

    def __init__(self, script=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []

    def probe(self, host, check_type, port, timeout_s):
        self.calls.append((host, check_type, port))
        q = self.script.get(host, [])
        return q.pop(0) if q else ProbeResult(True, 5.0, 0.0)


def dev(store, name="r1", host="10.0.0.1", **kw):
    base = dict(name=name, host=host, check_type="icmp", port=None, category="router", location="", notes="",
                latency_warn_ms=100, loss_warn_pct=20, down_after=2, enabled=1)
    return store.add_device(**{**base, **kw})


# ---------------- scope ----------------
@pytest.mark.parametrize("h", ["127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.5.5", "169.254.1.1", "::1", "localhost"])
def test_internal_hosts_allowed(h):
    assert validate_host(h) == h


@pytest.mark.parametrize("h", ["8.8.8.8", "1.1.1.1", "203.0.113.5"])
def test_public_hosts_refused(h, monkeypatch):
    monkeypatch.delenv("NETMON_ALLOW_PUBLIC", raising=False)
    with pytest.raises(ScopeError):
        validate_host(h)


@pytest.mark.parametrize("h", ["", "-n 100", "a b", "x;rm -rf /", "$(id)", "a" * 300, "not.resolvable.invalid"])
def test_malformed_hosts_refused(h):
    with pytest.raises(ScopeError):
        validate_host(h)


def test_public_allowed_only_with_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("NETMON_ALLOW_PUBLIC", "1")
    assert validate_host("8.8.8.8") == "8.8.8.8"


# ---------------- ping parsing ----------------
WIN_OK = "    Packets: Sent = 3, Received = 3, Lost = 0 (0% loss),\r\n    Minimum = 1ms, Maximum = 3ms, Average = 2ms"
WIN_LOSS = "Packets: Sent = 3, Received = 1, Lost = 2 (66% loss),\nMinimum = 4ms, Maximum = 4ms, Average = 4ms"
WIN_DOWN = "Packets: Sent = 3, Received = 0, Lost = 3 (100% loss),"
NIX_OK = "3 packets transmitted, 3 received, 0% packet loss, time 2003ms\nrtt min/avg/max/mdev = 0.040/0.052/0.071/0.013 ms"


def test_parse_ping_variants():
    assert parse_ping(WIN_OK) == ProbeResult(True, 2.0, 0.0)
    r = parse_ping(WIN_LOSS)
    assert r.ok and r.loss_pct == 66.0 and r.latency_ms == 4.0
    assert not parse_ping(WIN_DOWN).ok
    assert parse_ping(NIX_OK).latency_ms == 0.052
    assert not parse_ping("garbage").ok


# ---------------- alerts ----------------
def test_down_alert_after_consecutive_failures_and_recovery():
    s = Store()
    d = dev(s)
    p = FakeProber({"10.0.0.1": [ProbeResult(False, None, 100, "no reply")] * 2 + [ProbeResult(True, 3.0, 0)]})
    check_device(s, p, d)
    assert s.alerts("open") == []                       # 1 failure < down_after
    check_device(s, p, d)
    assert [a["kind"] for a in s.alerts("open")] == ["down"] and device_status(s, d) == "down"
    check_device(s, p, d)                               # recovery
    assert s.alerts("open") == [] and s.alerts("resolved")[0]["kind"] == "down"
    assert device_status(s, d) == "up"


def test_no_duplicate_open_alerts():
    s = Store()
    d = dev(s)
    p = FakeProber({"10.0.0.1": [ProbeResult(False, None, 100, "x")] * 6})
    for _ in range(6):
        check_device(s, p, d)
    assert len(s.alerts("open")) == 1


def test_latency_and_loss_alerts_and_resolution():
    s = Store()
    d = dev(s, latency_warn_ms=50, loss_warn_pct=10)
    p = FakeProber({"10.0.0.1": [ProbeResult(True, 80.0, 33.0), ProbeResult(True, 10.0, 0.0)]})
    check_device(s, p, d)
    assert {a["kind"] for a in s.alerts("open")} == {"latency", "loss"} and device_status(s, d) == "degraded"
    check_device(s, p, d)
    assert s.alerts("open") == [] and device_status(s, d) == "up"


def test_out_of_scope_drift_is_an_error_not_a_probe():
    class Drifting:
        def probe(self, *a):
            raise ScopeError("resolves to public address")
    s = Store()
    d = dev(s)
    r = check_device(s, Drifting(), d)
    assert not r["ok"] and "out of scope" in r["error"]


def test_paused_devices_are_skipped():
    s = Store()
    dev(s, "a", "10.0.0.1")
    dev(s, "b", "10.0.0.2", enabled=0)
    p = FakeProber()
    assert len(run_all(s, p)) == 1 and [c[0] for c in p.calls] == ["10.0.0.1"]


# ---------------- stats / report / metrics ----------------
def test_stats_and_percentiles():
    s = Store()
    d = dev(s)
    for ms in [10, 20, 30, 40, 100]:
        s.add_check(d["id"], True, ms, 0, "")
    s.add_check(d["id"], False, None, 100, "no reply")
    st = stats(s, d["id"], 60)
    assert st["checks"] == 6 and st["availability_pct"] == 83.33 and st["latency_avg_ms"] == 40.0
    assert st["latency_p95_ms"] == 100 and st["latency_max_ms"] == 100 and st["jitter_ms"] > 0
    assert p95([]) is None


def test_report_markdown_and_prometheus():
    s = Store()
    d = dev(s, "core-router")
    check_device(s, FakeProber({"10.0.0.1": [ProbeResult(True, 7.5, 0.0)]}), d)
    rep = build_report(s, 60)
    assert rep["summary"]["devices"] == 1 and rep["summary"]["up"] == 1 and rep["summary"]["overall_availability_pct"] == 100.0
    md = to_markdown(rep)
    assert "core-router" in md and "Network health report" in md and "authorised" in md
    prom = prometheus_text(s).decode()
    assert 'netmon_device_up{check="icmp",device="core-router",host="10.0.0.1"} 1.0' in prom
    assert "netmon_device_latency_ms" in prom and 'netmon_open_alerts{kind="down"} 0.0' in prom


# ---------------- real probes (local, authorised) ----------------
@pytest.fixture()
def tcp_server():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    stop = threading.Event()

    def loop():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                pass

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    yield srv.getsockname()[1]
    stop.set()
    srv.close()


def test_real_tcp_probe_up_and_down(tcp_server):
    pr = SystemProber()
    ok = pr.probe("127.0.0.1", "tcp", tcp_server, 2)
    assert ok.ok and ok.latency_ms is not None and ok.latency_ms < 500
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    bad = pr.probe("127.0.0.1", "tcp", free, 1)
    assert not bad.ok and "connect failed" in bad.error
    assert not pr.probe("127.0.0.1", "tcp", None, 1).ok


def test_real_icmp_probe_loopback():
    r = SystemProber().probe("127.0.0.1", "icmp", None, 2)
    assert r.ok and r.loss_pct == 0.0 and r.latency_ms is not None


def test_probe_refuses_public_targets(monkeypatch):
    monkeypatch.delenv("NETMON_ALLOW_PUBLIC", raising=False)
    with pytest.raises(ScopeError):
        SystemProber().probe("8.8.8.8", "icmp", None, 1)


# ---------------- API ----------------
@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(db_path=str(tmp_path / "t.db"), prober=FakeProber(), scheduler=False))


def test_api_device_lifecycle(client):
    r = client.post("/api/devices", json={"name": "sw1", "host": "10.0.0.5", "category": "switch"})
    assert r.status_code == 201 and r.json()["status"] == "unknown"
    did = r.json()["id"]
    assert client.post("/api/devices", json={"name": "sw1", "host": "10.0.0.6"}).status_code == 409
    assert client.post(f"/api/devices/{did}/check").json()["ok"] is True
    assert client.get("/api/devices").json()[0]["status"] == "up"
    p = client.patch(f"/api/devices/{did}", json={"latency_warn_ms": 2, "enabled": False}).json()
    assert p["latency_warn_ms"] == 2 and p["enabled"] is False and p["status"] == "paused"
    assert len(client.get(f"/api/devices/{did}/history").json()) == 1
    assert client.delete(f"/api/devices/{did}").status_code == 204
    assert client.get("/api/devices").json() == []


def test_api_validation(client):
    bad = [{"name": "x", "host": "8.8.8.8"}, {"name": "x", "host": "-n 5"}, {"name": "", "host": "10.0.0.1"},
           {"name": "x", "host": "10.0.0.1", "check_type": "tcp"}, {"name": "x", "host": "10.0.0.1", "check_type": "http"},
           {"name": "x", "host": "10.0.0.1", "latency_warn_ms": -1}, {"name": "x;y", "host": "10.0.0.1"},
           {"name": "x", "host": "10.0.0.1", "port": 70000, "check_type": "tcp"}]
    for b in bad:
        assert client.post("/api/devices", json=b).status_code == 422, b
    assert client.patch("/api/devices/999", json={"enabled": False}).status_code == 404
    assert client.patch("/api/devices/1", json={"host": "8.8.8.8"}).status_code in (404, 422)
    assert client.post("/api/devices/999/check").status_code == 404


def test_api_alerts_report_and_metrics(tmp_path):
    p = FakeProber({"10.0.0.9": [ProbeResult(False, None, 100, "no reply")] * 3})
    c = TestClient(create_app(db_path=str(tmp_path / "t.db"), prober=p, scheduler=False))
    c.post("/api/devices", json={"name": "dead", "host": "10.0.0.9"})
    for _ in range(2):
        c.post("/api/check-all")
    assert c.get("/api/alerts?status=open").json()[0]["kind"] == "down"
    rep = c.get("/api/report?minutes=60").json()
    assert rep["summary"]["down"] == 1 and rep["summary"]["open_alerts"] == 1
    assert "dead" in c.get("/api/report.md").text
    m = c.get("/metrics")
    assert m.status_code == 200 and 'netmon_device_up{check="icmp",device="dead",host="10.0.0.9"} 0.0' in m.text
    h = c.get("/api/health").json()
    assert h["status"] == "ok" and "private" in h["scope"]
    assert "Network Monitoring Dashboard" in c.get("/").text


def test_store_cascade_and_prune():
    s = Store()
    d = dev(s)
    s.add_check(d["id"], True, 1.0, 0, "", ts="2020-01-01T00:00:00+00:00")
    s.add_check(d["id"], True, 2.0, 0, "")
    assert s.prune(30) == 1
    s.open_alert(d["id"], "down", "x")
    s.delete_device(d["id"])
    assert s.alerts() == [] and s.history(d["id"], "2000") == []
