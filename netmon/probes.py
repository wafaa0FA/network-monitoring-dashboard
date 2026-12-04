"""Active probes: ICMP echo (system ping, no raw sockets) and TCP connect."""
from __future__ import annotations

import platform
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Protocol

from .scope import validate_host


@dataclass
class ProbeResult:
    ok: bool
    latency_ms: float | None = None   # None when unreachable
    loss_pct: float = 0.0
    error: str = ""


class Prober(Protocol):
    def probe(self, host: str, check_type: str, port: int | None, timeout_s: float) -> ProbeResult: ...


_WIN_LOSS = re.compile(r"\((\d+)% loss\)")
_WIN_AVG = re.compile(r"Average = (\d+)ms")
_NIX_LOSS = re.compile(r"(\d+(?:\.\d+)?)% packet loss")
_NIX_AVG = re.compile(r"= [\d.]+/([\d.]+)/")
PING_COUNT = 3


def parse_ping(output: str) -> ProbeResult:
    """Parse Windows or Linux/macOS ping summaries."""
    loss = _WIN_LOSS.search(output) or _NIX_LOSS.search(output)
    avg = _WIN_AVG.search(output) or _NIX_AVG.search(output)
    if not loss:
        return ProbeResult(False, None, 100.0, "unparseable ping output")
    loss_pct = float(loss.group(1))
    if loss_pct >= 100 or not avg:
        return ProbeResult(False, None, loss_pct, "no reply")
    return ProbeResult(True, float(avg.group(1)), loss_pct)


class SystemProber:
    def probe(self, host: str, check_type: str, port: int | None, timeout_s: float = 2.0) -> ProbeResult:
        host = validate_host(host)  # re-validated on every probe (DNS can change)
        if check_type == "icmp":
            return self._icmp(host, timeout_s)
        if check_type == "tcp":
            if not port or not (1 <= port <= 65535):
                return ProbeResult(False, None, 100.0, "invalid port")
            return self._tcp(host, port, timeout_s)
        return ProbeResult(False, None, 100.0, f"unknown check type {check_type}")

    @staticmethod
    def _icmp(host: str, timeout_s: float) -> ProbeResult:
        win = platform.system() == "Windows"
        if win:
            cmd = ["ping", "-n", str(PING_COUNT), "-w", str(int(timeout_s * 1000)), host]
        else:
            cmd = ["ping", "-c", str(PING_COUNT), "-W", str(max(1, int(timeout_s))), "--", host]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s * PING_COUNT + 5, shell=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return ProbeResult(False, None, 100.0, f"ping failed: {exc}")
        return parse_ping(r.stdout + r.stderr)

    @staticmethod
    def _tcp(host: str, port: int, timeout_s: float) -> ProbeResult:
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout_s):
                pass
        except OSError as exc:
            return ProbeResult(False, None, 100.0, f"connect failed: {type(exc).__name__}")
        return ProbeResult(True, round((time.perf_counter() - t0) * 1000, 2), 0.0)
