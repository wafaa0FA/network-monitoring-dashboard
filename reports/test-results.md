# Test results - Network Monitoring Dashboard 0.1.0

Environment: Windows 11 (10.0.26300), Python 3.13.17, pytest 9.2.0, FastAPI 0.165.0, Prometheus 3.16.0 (Docker), Microsoft Edge + Playwright for screenshots/recording. Date: 2026-12-02.

| Check | Command | Result |
|---|---|---|
| Test suite | `python -m pytest -q` | 33 passed (~4 s) |
| Dependency audit | `python -m pip_audit -r requirements.txt` | No known vulnerabilities found |
| Secret scan (tree) | `gitleaks dir .` | no leaks (history scan repeated after commit; see tracker) |
| Live monitoring run | 6 loopback services, 10 s interval | 1 down alert (closed port, after 2 failed checks), 1 latency alert (deliberately low threshold), 4 devices up |
| Prometheus | Prometheus 3.16.0 container scraping `/metrics` | target `up`; `netmon_device_up` returned for all 6 devices; `netmon_device_latency_ms` graphed |
| UI | Playwright + Edge | dashboard, device detail, 420 px mobile layout captured; demo recorded (17 s) |

Real-probe tests: `SystemProber` TCP connect to a local listening socket (up, sub-500 ms) and to a freshly released port (down); real `ping 127.0.0.1` through the OS; scope guard rejects public targets with a real DNS resolution path.

Defects found and fixed during development:
1. Python's `ipaddress.is_private` treats RFC 5737 documentation ranges as private, so `203.0.113.5` passed the scope guard. Documentation ranges are now excluded.
2. A dangling comment-only block left an `IndentationError` in the engine (caught by the first test run).
3. The UI fetched device histories sequentially, so a screenshot taken at page load showed a partially rendered table; histories are now fetched in parallel and screenshots wait for data.

Not tested: real router/switch hardware, ICMP against remote hosts, SNMP, notifications, load with hundreds of devices, Grafana, Linux/macOS (ping parsers are unit-tested with sample outputs only), clean-machine install, authentication (none exists).
