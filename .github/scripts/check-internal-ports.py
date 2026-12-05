#!/usr/bin/env python3
"""Fail when an internal service could be reached from another machine.

Postgres, the pricing engine (unauthenticated, plaintext gRPC) and the
market-data service must only ever be published on 127.0.0.1. BIND_ADDR moves
the portal and the API; it must never move these. Every compose file is
rendered with BIND_ADDR=0.0.0.0 (the setting someone uses to share the portal)
and every published port of an internal service must still be loopback.

Also refuses POSTGRES_HOST_AUTH_METHOD=trust (password-less database access).

Usage: python3 .github/scripts/check-internal-ports.py   (from the repository root)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTERNAL = {"postgres", "quantra-engine", "market_data"}
STACKS: list[list[Path]] = [
    [ROOT / "docker-compose.yml"],
    [ROOT / "docker-compose.yml", ROOT / "docker-compose.dev.yml"],
    [ROOT / "deploy" / "docker-compose.release.yml"],
    [ROOT / "backend" / "docker-compose.yml"],
]
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def render(files: list[Path]) -> dict:
    env = dict(os.environ)
    env["BIND_ADDR"] = "0.0.0.0"
    env.setdefault("QUANTRA_VERSION", "0.0.0-ports")
    cmd = ["docker", "compose"]
    for f in files:
        cmd += ["-f", str(f)]
    cmd += [
        "--project-directory",
        str(files[0].parent),
        "--project-name",
        "ports",
        "--profile",
        "*",
        "config",
        "--format",
        "json",
    ]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True, env=env)
    return json.loads(out.stdout)


def problems(files: list[Path]) -> list[str]:
    label = " + ".join(str(f.relative_to(ROOT)) for f in files)
    found: list[str] = []
    for name, svc in render(files).get("services", {}).items():
        env = svc.get("environment") or {}
        if str(env.get("POSTGRES_HOST_AUTH_METHOD", "")).lower() == "trust":
            found.append(f"{label}: {name} sets POSTGRES_HOST_AUTH_METHOD=trust")
        if name not in INTERNAL:
            continue
        for port in svc.get("ports") or []:
            host_ip = port.get("host_ip") or "0.0.0.0"
            if host_ip not in LOOPBACK:
                found.append(
                    f"{label}: {name} publishes {port.get('target')} on {host_ip} "
                    "(must be 127.0.0.1, never BIND_ADDR)"
                )
    return found


def main() -> int:
    errors: list[str] = []
    for files in STACKS:
        errors += problems(files)
    if errors:
        print("internal ports: FAIL", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        return 1
    print(f"internal ports: OK ({len(STACKS)} stacks, BIND_ADDR=0.0.0.0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
