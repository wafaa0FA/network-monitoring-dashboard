# Security Policy

Defensive, educational project. Report vulnerabilities via a private security advisory once published.

- Monitoring is **active** (ICMP/TCP traffic). Use it only against devices you own or are explicitly authorised to monitor.
- Targets are limited to private, loopback and link-local addresses by default. `NETMON_ALLOW_PUBLIC=1` removes that guard; do so only with authorisation.
- The server binds to `127.0.0.1` and has **no authentication or TLS**. Do not expose it to untrusted networks.
