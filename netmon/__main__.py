"""Run: python -m netmon [--host 127.0.0.1] [--port 8200]"""
import argparse

import uvicorn


def main() -> None:
    p = argparse.ArgumentParser(prog="netmon")
    p.add_argument("--host", default="127.0.0.1", help="bind address (default: loopback only)")
    p.add_argument("--port", type=int, default=8200)
    a = p.parse_args()
    uvicorn.run("netmon.app:create_app", factory=True, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
