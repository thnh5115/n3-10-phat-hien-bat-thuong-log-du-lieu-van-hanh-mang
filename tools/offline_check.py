"""Offline readiness and allowlist preflight; deliberately does not create archives."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = (
    "poc/__init__.py",
    "poc/backend/__init__.py",
    "poc/backend/app.py",
    "poc/backend/fixtures/public_anomalies.json",
    "poc/contracts/README.md",
    "poc/contracts/public_anomaly.schema.json",
    "poc/frontend/app.js",
    "poc/frontend/index.html",
    "poc/frontend/styles.css",
    "poc/ml/public/anomalies.json",
    "poc/README.md",
)


def plan() -> dict:
    entries = []
    for name in ALLOWLIST:
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"missing or unsafe allowlist file: {name}")
        data = path.read_bytes()
        entries.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return {"mode": "preflight-only-no-archive", "files": entries}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="validate allowlist and print hashes; no ZIP is written")
    args = parser.parse_args()
    if not args.plan:
        parser.error("--plan is required; packaging is intentionally not implemented")
    try:
        print(json.dumps(plan(), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
