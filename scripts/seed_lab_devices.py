"""Register this machine's own lab services as monitored devices (loopback only).

Usage: python scripts/seed_lab_devices.py [--url http://127.0.0.1:8200]
Everything registered here is a service on the local machine that the owner runs.
"""
import argparse
import json
import urllib.error
import urllib.request

DEVICES = [
    {"name": "loopback-icmp", "host": "127.0.0.1", "check_type": "icmp", "category": "workstation", "notes": "local ICMP echo"},
    {"name": "ollama-api", "host": "127.0.0.1", "check_type": "tcp", "port": 11434, "category": "service", "notes": "local LLM runtime"},
    {"name": "wazuh-indexer", "host": "127.0.0.1", "check_type": "tcp", "port": 9200, "category": "service",
     "latency_warn_ms": 0.05, "notes": "demo threshold set deliberately low to exercise the latency alert"},
    {"name": "wazuh-api", "host": "127.0.0.1", "check_type": "tcp", "port": 55000, "category": "service"},
    {"name": "wazuh-dashboard", "host": "127.0.0.1", "check_type": "tcp", "port": 8443, "category": "service"},
    {"name": "closed-port-demo", "host": "127.0.0.1", "check_type": "tcp", "port": 59999, "category": "other",
     "notes": "nothing listens here: expected to be DOWN, used to demonstrate down alerts"},
]


def post(url: str, body: dict) -> str:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return f"{r.status} created"
    except urllib.error.HTTPError as e:
        return f"{e.code} {e.read().decode()[:80]}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8200")
    a = ap.parse_args()
    for d in DEVICES:
        print(f"{d['name']:20s} {post(a.url + '/api/devices', d)}")


if __name__ == "__main__":
    main()
