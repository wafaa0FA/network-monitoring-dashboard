"""FastAPI application."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from . import __version__
from .engine import Scheduler, check_device, device_status, run_all, stats
from .probes import Prober, SystemProber
from .report import build_report, prometheus_text, to_markdown
from .scope import ScopeError, validate_host
from .store import Store, ago

STATIC = Path(__file__).parent / "static"
CATEGORIES = ["router", "switch", "firewall", "server", "workstation", "service", "other"]


class DeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[\w .\-/()]+$")
    host: str = Field(min_length=1, max_length=253)
    check_type: Literal["icmp", "tcp"] = "icmp"
    port: int | None = Field(default=None, ge=1, le=65535)
    category: Literal["router", "switch", "firewall", "server", "workstation", "service", "other"] = "other"
    location: str = Field(default="", max_length=80)
    notes: str = Field(default="", max_length=300)
    latency_warn_ms: float = Field(default=200, gt=0, le=60000)
    loss_warn_pct: float = Field(default=20, ge=0, le=100)
    down_after: int = Field(default=2, ge=1, le=20)
    enabled: bool = True

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        try:
            return validate_host(v)
        except ScopeError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def _port(self):
        if self.check_type == "tcp" and not self.port:
            raise ValueError("port is required for tcp checks")
        if self.check_type == "icmp":
            self.port = None
        return self


class DevicePatch(BaseModel):
    host: str | None = None
    category: Literal["router", "switch", "firewall", "server", "workstation", "service", "other"] | None = None
    location: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=300)
    latency_warn_ms: float | None = Field(default=None, gt=0, le=60000)
    loss_warn_pct: float | None = Field(default=None, ge=0, le=100)
    down_after: int | None = Field(default=None, ge=1, le=20)
    enabled: bool | None = None

    @field_validator("host")
    @classmethod
    def _host(cls, v):
        if v is None:
            return v
        try:
            return validate_host(v)
        except ScopeError as exc:
            raise ValueError(str(exc)) from exc


def create_app(db_path: str | None = None, prober: Prober | None = None, scheduler: bool | None = None,
               interval_s: float | None = None) -> FastAPI:
    app = FastAPI(title="Network Monitoring Dashboard", version=__version__)
    store = Store(db_path or os.environ.get("NETMON_DB", "data/netmon.db"))
    prober = prober or SystemProber()
    interval = interval_s or float(os.environ.get("NETMON_INTERVAL", "30"))
    sched = Scheduler(store, prober, interval)
    app.state.store, app.state.scheduler = store, sched
    if scheduler if scheduler is not None else os.environ.get("NETMON_SCHEDULER", "1") == "1":
        @app.on_event("startup")
        def _start():
            sched.start()

        @app.on_event("shutdown")
        def _stop():
            sched.stop()

    def _row(d: dict) -> dict:
        return {**d, "enabled": bool(d["enabled"]), "status": device_status(store, d),
                "last": (store.recent_checks(d["id"], 1) or [None])[0], "stats_24h": stats(store, d["id"], 1440)}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "interval_s": interval, "scheduler_rounds": sched.rounds,
                "last_run": sched.last_run, "scope": "public targets allowed" if os.environ.get("NETMON_ALLOW_PUBLIC") == "1" else "private/loopback only"}

    @app.get("/api/devices")
    def list_devices():
        return [_row(d) for d in store.devices()]

    @app.post("/api/devices", status_code=201)
    def add_device(d: DeviceIn):
        try:
            dev = store.add_device(**d.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409, "a device with this name already exists")
        return _row(dev)

    def _dev(did: int) -> dict:
        d = store.device(did)
        if d is None:
            raise HTTPException(404, "device not found")
        return d

    @app.patch("/api/devices/{did}")
    def patch_device(did: int, p: DevicePatch):
        _dev(did)
        fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in p.model_dump(exclude_none=True).items()}
        return _row(store.update_device(did, **fields))

    @app.delete("/api/devices/{did}", status_code=204)
    def delete_device(did: int):
        _dev(did)
        store.delete_device(did)
        return Response(status_code=204)

    @app.post("/api/devices/{did}/check")
    def check_now(did: int):
        return check_device(store, prober, _dev(did))

    @app.post("/api/check-all")
    def check_all():
        return run_all(store, prober)

    @app.get("/api/devices/{did}/history")
    def history(did: int, minutes: float = 60):
        _dev(did)
        return store.history(did, ago(max(1, min(minutes, 60 * 24 * 30))))

    @app.get("/api/alerts")
    def alerts(status: Literal["open", "resolved"] | None = None):
        return store.alerts(status)

    @app.get("/api/report")
    def report(minutes: float = 60):
        return build_report(store, max(1, min(minutes, 60 * 24 * 30)))

    @app.get("/api/report.md", response_class=PlainTextResponse)
    def report_md(minutes: float = 60):
        return to_markdown(build_report(store, max(1, min(minutes, 60 * 24 * 30))))

    @app.get("/metrics")
    def metrics():
        return Response(prometheus_text(store), media_type="text/plain; version=0.0.4")

    @app.get("/api/categories")
    def categories():
        return CATEGORIES

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app
