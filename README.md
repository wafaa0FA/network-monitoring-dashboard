# Network Monitoring Dashboard

A network infrastructure monitoring platform: it actively probes devices you are **authorised to monitor** (ICMP echo and TCP connect), stores the history in SQLite, raises configurable alerts, produces health reports and exports Prometheus metrics. All values come from real probes; nothing is simulated.

## Problem statement
Operators need to know quickly which devices are down or slow, how stable they have been, and when thresholds were crossed, without deploying a heavy monitoring suite for a small lab or site.

## Objectives
- Monitor availability and latency of an authorised device inventory.
- Keep historical metrics and show trends.
- Alert on down / high latency / packet loss with per-device thresholds.
- Generate network health reports.
- Integrate with Prometheus; refuse out-of-scope (public) targets by default.

## Features
| Area | Detail |
|---|---|
| Probes | system `ping` (no raw sockets, 3 echoes: avg latency + loss) and TCP connect timing |
| Inventory | CRUD, categories, location, notes, pause/resume |
| History | SQLite checks, per-device latency chart, sparkline trend, 15 min / 1 h / 24 h windows |
| Alerts | `down` (N consecutive failures), `latency`, `loss`; opened once, auto-resolved on recovery |
| Reports | Markdown/JSON health report: availability, avg/p95/max latency, jitter, alerts in window |
| Prometheus | `/metrics`: `netmon_device_up`, `netmon_device_latency_ms`, `netmon_device_packet_loss_percent`, `netmon_open_alerts` |
| Scope guard | only private / loopback / link-local targets (documentation ranges excluded); validated when added **and** on every probe; public targets need `NETMON_ALLOW_PUBLIC=1` |
| UI | responsive dark/light dashboard, loading/empty/error states, keyboard-accessible rows |

## Architecture
```mermaid
flowchart LR
  subgraph Monitor["python -m netmon"]
    SCH[Scheduler thread<br/>every N s] --> ENG[Engine: probe + evaluate]
    ENG --> PR[Probes: ping / TCP]
    ENG --> DB[(SQLite: devices, checks, alerts)]
    API[FastAPI] <--> DB
    API --> REP[Health report]
    API --> MET[/metrics/]
    SG[Scope guard] -. validates .-> PR
    SG -. validates .-> API
  end
  PR -->|ICMP / TCP| DEV[(Authorised devices)]
  UI[Web dashboard] <--> API
  PROM[Prometheus] -->|scrape| MET
```

## Technology stack
Python 3.13, FastAPI, Pydantic, SQLite, prometheus-client, vanilla JS + inline SVG charts, pytest, Playwright (screenshots only), Prometheus (verified in Docker).

## Installation
```powershell
git clone <repo-url> network-monitoring-dashboard; cd network-monitoring-dashboard
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

## Configuration
See [`.env.example`](.env.example): `NETMON_DB`, `NETMON_INTERVAL`, `NETMON_SCHEDULER`, `NETMON_ALLOW_PUBLIC`. The server binds to `127.0.0.1` and has **no authentication**.

## Usage
```powershell
python -m netmon                       # http://127.0.0.1:8200
python scripts/seed_lab_devices.py     # optional: registers this machine's own lab services (loopback only)
```
```powershell
curl.exe -X POST http://127.0.0.1:8200/api/devices -H "Content-Type: application/json" -d '{\"name\":\"core-switch\",\"host\":\"192.0.2.2\",\"check_type\":\"icmp\",\"category\":\"switch\"}'
curl.exe -X POST http://127.0.0.1:8200/api/check-all
curl.exe "http://127.0.0.1:8200/api/report.md?minutes=60"
curl.exe http://127.0.0.1:8200/metrics
```
Interactive API docs: `/docs`.

### Prometheus
[`deploy/prometheus.yml`](deploy/prometheus.yml) is the scrape config. Set the target to an address of the monitor that the container can reach (Docker Desktop: the host side of the WSL/Docker network). Do not expose the monitor to untrusted networks.

## Screenshots
Real captures from the running monitor (devices are services on the developer machine; one is *deliberately* a closed port and one has a *deliberately* tiny latency threshold to exercise the alerts).

| | |
|---|---|
| ![Dashboard](screenshots/dashboard.png) | ![Device detail](screenshots/device-detail.png) |
| ![Prometheus](screenshots/prometheus-graph.png) | ![Mobile](screenshots/mobile.png) |

Sample report from the live run: [reports/sample-health-report.md](reports/sample-health-report.md).

## Testing
```powershell
python -m pytest -q
python -m pip_audit -r requirements.txt
gitleaks git . ; gitleaks dir .
```

## Actual test results
Executed 2026-12-02 on Windows 11, Python 3.13:
- `pytest`: **33 passed** (scope guard, ping parsing for Windows/Linux formats, alert state machine, statistics, report/metrics, real TCP and real ICMP probes against loopback, API validation, persistence).
- Live run: 6 real devices probed every 10 s; a closed port produced a `down` alert after 2 failed checks, a low threshold produced a `latency` alert, and the other services stayed `up`.
- Prometheus 3.16.0 container scraped `/metrics` (target `up`) and returned `netmon_device_up` for all devices.
- `pip-audit`: no known vulnerabilities; `gitleaks`: no leaks (see [reports/test-results.md](reports/test-results.md)).

## Security considerations
- **Authorised targets only**: scope guard on add and on every probe; hostnames are re-resolved so DNS changes cannot redirect probes outside the allowed ranges; option-injection (`-n 100`) and shell metacharacters are rejected; probes use `subprocess` without a shell.
- No authentication or TLS (loopback by default). Do not publish the port; Prometheus scraping requires reachability, so use an isolated interface.
- Inputs validated with Pydantic; SQL uses parameters (column names for updates come from a fixed allow-list); UI renders with `textContent`.
- Monitoring is active (it sends packets): run it only against your own or explicitly authorised infrastructure.

## Known limitations
- ICMP latency has 1 ms resolution on Windows (sub-ms values read as 0 ms); TCP latency has sub-ms resolution.
- Closed ports on Windows loopback appear as timeouts (about 2 s per probe).
- Checks run concurrently (8 workers) but one slow device delays that round; no per-device schedules, no SNMP, no traceroute, no email/webhook notifications.
- Single process, SQLite; no authentication/RBAC; no data retention job is scheduled (`Store.prune` exists).
- Only loopback services were monitored in the live run; no router/switch hardware was tested.
- Grafana is not included or tested.

## Future improvements
SNMP interface counters, notification channels, per-device intervals, retention scheduling, Grafana dashboards, authentication and TLS, containerised deployment.

## Repository layout
`netmon/` source (`scope`, `probes`, `store`, `engine`, `report`, `app`) · `scripts/` · `deploy/` · `tests/` · `docs/` · `reports/` · `screenshots/`
