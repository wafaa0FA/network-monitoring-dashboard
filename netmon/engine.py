"""Monitoring engine: run checks, evaluate alert thresholds, compute statistics."""
from __future__ import annotations

import statistics
import threading
from concurrent.futures import ThreadPoolExecutor

from .probes import Prober, ProbeResult
from .scope import ScopeError
from .store import Store, ago

KINDS = ("down", "latency", "loss")


def check_device(store: Store, prober: Prober, dev: dict, timeout_s: float = 2.0) -> dict:
    try:
        res = prober.probe(dev["host"], dev["check_type"], dev["port"], timeout_s)
    except ScopeError as exc:  # device drifted out of scope (e.g. DNS change): treat as an error, never probe
        res = ProbeResult(False, None, 100.0, f"out of scope: {exc}")
    store.add_check(dev["id"], res.ok, res.latency_ms, res.loss_pct, res.error)
    evaluate(store, dev, res)
    return {"device_id": dev["id"], "ok": res.ok, "latency_ms": res.latency_ms, "loss_pct": res.loss_pct, "error": res.error}


def evaluate(store: Store, dev: dict, res: ProbeResult) -> None:
    did = dev["id"]
    recent = store.recent_checks(did, dev["down_after"])
    down = len(recent) >= dev["down_after"] and all(not c["ok"] for c in recent)
    if down:
        store.open_alert(did, "down", f"{dev['name']} unreachable for {dev['down_after']} consecutive checks ({res.error or 'no reply'})")
    elif res.ok:
        store.resolve_alert(did, "down")
    if res.ok and res.latency_ms is not None:
        if res.latency_ms > dev["latency_warn_ms"]:
            store.open_alert(did, "latency", f"latency {res.latency_ms} ms exceeds {dev['latency_warn_ms']} ms")
        else:
            store.resolve_alert(did, "latency")
    if res.ok and res.loss_pct > dev["loss_warn_pct"]:
        store.open_alert(did, "loss", f"packet loss {res.loss_pct}% exceeds {dev['loss_warn_pct']}%")
    elif res.ok:
        store.resolve_alert(did, "loss")
    # When a device is unreachable, existing latency/loss alerts are intentionally left as they were.


def run_all(store: Store, prober: Prober, timeout_s: float = 2.0, workers: int = 8) -> list[dict]:
    devs = [d for d in store.devices() if d["enabled"]]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda d: check_device(store, prober, d, timeout_s), devs))


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


def stats(store: Store, did: int, minutes: float) -> dict:
    rows = store.history(did, ago(minutes))
    lat = [r["latency_ms"] for r in rows if r["ok"] and r["latency_ms"] is not None]
    n = len(rows)
    return {"checks": n, "availability_pct": round(100 * sum(r["ok"] for r in rows) / n, 2) if n else None,
            "latency_avg_ms": round(statistics.fmean(lat), 2) if lat else None,
            "latency_p95_ms": round(p95(lat), 2) if lat else None,
            "latency_max_ms": max(lat) if lat else None,
            "jitter_ms": round(statistics.pstdev(lat), 2) if len(lat) > 1 else (0.0 if lat else None)}


def device_status(store: Store, dev: dict) -> str:
    last = store.recent_checks(dev["id"], 1)
    if not dev["enabled"]:
        return "paused"
    if not last:
        return "unknown"
    open_kinds = {a["kind"] for a in store.alerts("open") if a["device"] == dev["name"]}
    if "down" in open_kinds or not last[0]["ok"]:
        return "down"
    return "degraded" if open_kinds else "up"


class Scheduler:
    def __init__(self, store: Store, prober: Prober, interval_s: float, timeout_s: float = 2.0) -> None:
        self.store, self.prober, self.interval, self.timeout = store, prober, interval_s, timeout_s
        self._stop = threading.Event()
        self._t: threading.Thread | None = None
        self.last_run: str | None = None
        self.rounds = 0

    def start(self) -> None:
        if self._t and self._t.is_alive():
            return
        self._stop.clear()
        self._t = threading.Thread(target=self._loop, name="netmon-scheduler", daemon=True)
        self._t.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                run_all(self.store, self.prober, self.timeout)
                self.rounds += 1
                from .store import now
                self.last_run = now()
            except Exception:  # keep the loop alive; individual probe errors are already handled
                pass
            self._stop.wait(self.interval)

    def stop(self) -> None:
        self._stop.set()
