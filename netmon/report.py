"""Network health report (JSON structure + Markdown rendering) and Prometheus exposition."""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Gauge, generate_latest

from . import __version__
from .engine import device_status, stats
from .store import Store, now


def build_report(store: Store, minutes: float) -> dict:
    devs = store.devices()
    rows = []
    for d in devs:
        s = stats(store, d["id"], minutes)
        rows.append({"id": d["id"], "name": d["name"], "host": d["host"], "check": d["check_type"] + (f":{d['port']}" if d["port"] else ""),
                     "category": d["category"], "status": device_status(store, d), **s})
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("up", "degraded", "down", "paused", "unknown")}
    avail = [r["availability_pct"] for r in rows if r["availability_pct"] is not None]
    alerts = store.alerts(limit=500)
    window_alerts = [a for a in alerts if a["opened_at"] >= _since(minutes)]
    score = round(sum(avail) / len(avail), 2) if avail else None
    return {"generated_at": now(), "window_minutes": minutes, "version": __version__, "summary": {
        "devices": len(rows), **counts, "overall_availability_pct": score, "open_alerts": sum(1 for a in alerts if a["status"] == "open"),
        "alerts_in_window": len(window_alerts)}, "devices": rows, "alerts": window_alerts[:100]}


def _since(minutes: float) -> str:
    from .store import ago
    return ago(minutes)


def to_markdown(rep: dict) -> str:
    s = rep["summary"]
    L = [f"# Network health report", "", f"Generated: {rep['generated_at']}  |  Window: last {rep['window_minutes']:g} minutes", "",
         "## Summary", "",
         f"- Devices: {s['devices']} (up {s['up']}, degraded {s['degraded']}, down {s['down']}, paused {s['paused']}, unknown {s['unknown']})",
         f"- Overall availability: {s['overall_availability_pct'] if s['overall_availability_pct'] is not None else 'n/a'}%",
         f"- Open alerts: {s['open_alerts']}  |  Alerts in window: {s['alerts_in_window']}", "", "## Devices", "",
         "| Device | Host | Check | Status | Availability | Avg ms | P95 ms | Max ms | Jitter ms | Checks |", "|---|---|---|---|---|---|---|---|---|---|"]
    f = lambda v: "-" if v is None else v
    for d in rep["devices"]:
        L.append(f"| {d['name']} | {d['host']} | {d['check']} | {d['status']} | {f(d['availability_pct'])}% | {f(d['latency_avg_ms'])} | "
                 f"{f(d['latency_p95_ms'])} | {f(d['latency_max_ms'])} | {f(d['jitter_ms'])} | {d['checks']} |")
    L += ["", "## Alerts in window", ""]
    L += [f"- [{a['status']}] {a['kind']} - {a['device']}: {a['detail']} (opened {a['opened_at']})" for a in rep["alerts"]] or ["_None._"]
    L += ["", "_Generated from live active probes of the configured, authorised devices._", ""]
    return "\n".join(L)


def prometheus_text(store: Store) -> bytes:
    reg = CollectorRegistry()
    up = Gauge("netmon_device_up", "1 if the last check succeeded", ["device", "host", "check"], registry=reg)
    lat = Gauge("netmon_device_latency_ms", "Latency of the last successful check in ms", ["device", "host", "check"], registry=reg)
    loss = Gauge("netmon_device_packet_loss_percent", "Packet loss of the last check", ["device", "host", "check"], registry=reg)
    open_alerts = Gauge("netmon_open_alerts", "Open alerts by kind", ["kind"], registry=reg)
    for d in store.devices():
        last = store.recent_checks(d["id"], 1)
        if not last:
            continue
        lbl = (d["name"], d["host"], d["check_type"])
        up.labels(*lbl).set(last[0]["ok"])
        loss.labels(*lbl).set(last[0]["loss_pct"])
        if last[0]["latency_ms"] is not None:
            lat.labels(*lbl).set(last[0]["latency_ms"])
    counts = {"down": 0, "latency": 0, "loss": 0}
    for a in store.alerts("open"):
        counts[a["kind"]] = counts.get(a["kind"], 0) + 1
    for k, v in counts.items():
        open_alerts.labels(k).set(v)
    return generate_latest(reg)
