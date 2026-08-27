"""Probe: NYRA main app connectivity (HTTP + WS).

Usage:
    .venv\\Scripts\\python.exe scripts\\probe_nyra.py [--http http://127.0.0.1:8000]
"""

from __future__ import annotations

import argparse
import asyncio
import sys

import httpx


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    base = args.http.rstrip("/")

    ok = False
    async with httpx.AsyncClient(timeout=5) as client:
        for path in ("/api/health", "/health", "/docs", "/"):
            try:
                resp = await client.get(base + path)
                print(f"HTTP GET {path} -> {resp.status_code}")
                if resp.status_code < 500:
                    ok = True
                    break
            except Exception as exc:  # noqa: BLE001
                print(f"HTTP GET {path} failed: {type(exc).__name__}")

    try:
        import websockets

        ws_url = base.replace("http", "ws") + "/api/ws"
        async with websockets.connect(ws_url, open_timeout=5) as ws:
            first = await asyncio.wait_for(ws.recv(), timeout=5)
            print(f"WS connected, first message: {first[:200]}")
    except Exception as exc:  # noqa: BLE001
        print(f"WS connect failed: {type(exc).__name__}: {exc}")

    print("PASS" if ok else "NYRA backend unreachable")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
