"""Capture real screenshots of the running app (and optionally Prometheus) with Playwright + Edge.

Usage: python scripts/screenshots.py --url http://127.0.0.1:8200 --out screenshots [--prom http://127.0.0.1:9090]
"""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8200")
    ap.add_argument("--out", default="screenshots")
    ap.add_argument("--prom", default=None)
    ap.add_argument("--device", default="2")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        pg = b.new_page(viewport={"width": 1400, "height": 1000}, color_scheme="dark")
        pg.goto(a.url)
        pg.wait_for_selector("#devs tr.row")
        pg.wait_for_selector("#alerts .alert")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "dashboard.png"), full_page=True)
        pg.goto(f"{a.url}/?device={a.device}")
        pg.wait_for_selector("#chart svg")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "device-detail.png"), full_page=True)
        pg.set_viewport_size({"width": 420, "height": 900})
        pg.goto(a.url)
        pg.wait_for_selector("#devs tr.row")
        pg.screenshot(path=str(out / "mobile.png"), full_page=True)
        if a.prom:
            pg.set_viewport_size({"width": 1200, "height": 800})
            pg.goto(f"{a.prom}/graph?g0.expr=netmon_device_latency_ms&g0.tab=0&g0.range_input=15m")
            pg.wait_for_selector("canvas, .uplot, svg", timeout=20000)
            pg.wait_for_timeout(3000)
            pg.screenshot(path=str(out / "prometheus-graph.png"))
        b.close()
    print("screenshots written to", out)


if __name__ == "__main__":
    main()
