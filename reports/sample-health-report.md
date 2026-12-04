# Network health report

Generated: 2026-12-02T20:08:35+00:00  |  Window: last 60 minutes

## Summary

- Devices: 7 (up 5, degraded 1, down 1, paused 0, unknown 0)
- Overall availability: 85.71%
- Open alerts: 2  |  Alerts in window: 2

## Devices

| Device | Host | Check | Status | Availability | Avg ms | P95 ms | Max ms | Jitter ms | Checks |
|---|---|---|---|---|---|---|---|---|---|
| closed-port-demo | 127.0.0.1 | tcp:59999 | down | 0.0% | - | - | - | - | 16 |
| loopback-icmp | 127.0.0.1 | icmp | up | 100.0% | 0.0 | 0.0 | 0.0 | 0.0 | 16 |
| ollama-api | 127.0.0.1 | tcp:11434 | up | 100.0% | 0.89 | 1.85 | 3.44 | 0.74 | 16 |
| recheck-ollama | 127.0.0.1 | tcp:11434 | up | 100.0% | 0.78 | 0.81 | 0.81 | 0.03 | 2 |
| wazuh-api | 127.0.0.1 | tcp:55000 | up | 100.0% | 1.94 | 9.62 | 12.8 | 3.56 | 16 |
| wazuh-dashboard | 127.0.0.1 | tcp:8443 | up | 100.0% | 2.53 | 10.77 | 11.59 | 3.95 | 16 |
| wazuh-indexer | 127.0.0.1 | tcp:9200 | degraded | 100.0% | 2.35 | 10.03 | 11.2 | 3.78 | 16 |

## Alerts in window

- [open] down - closed-port-demo: closed-port-demo unreachable for 2 consecutive checks (connect failed: TimeoutError) (opened 2026-12-02T20:06:02+00:00)
- [open] latency - wazuh-indexer: latency 2.8 ms exceeds 0.05 ms (opened 2026-12-02T20:05:48+00:00)

_Generated from live active probes of the configured, authorised devices._
