# N3.10 PoC run, test, and offline packaging guidance

**Status: local synthetic PoC, not full-ready.** Independent source-slice QA passed narrowly; full T-PRE/holdout/product/production acceptance remains blocked. The DevOps artifact is a local serving-only fixture for exact-artifact QA, not a release or acceptance. No OpenSearch, private-host isolation, production suitability, dataset-rights, or full-quality-gate claim.

## Environments (separate; do not combine)

### Backend + API/static tests
Run from project root:

```bat
poc\backend\.venv\Scripts\python.exe -m pytest poc\tests\test_backend_api.py poc\tests\test_backend_security.py poc\tests\test_frontend_static.py -q
```

Observed 2026-12-07: exit 0, 15 passed (Director execution). Backend venv CPython 3.12.13; FastAPI 0.165.2, uvicorn 0.56.0, Pydantic 2.14.4, httpx 0.29.0, pytest 9.2.0. Full observed inventory: `poc/reports/devops-readiness.md`. Rerun after source changes; this is not independent QA.

### ML pipeline tests

```bat
_work\master_research\experiments\data_ml\.venv\Scripts\python.exe -m pytest poc\tests\test_ml_pipeline.py -q
```

Observed 2026-12-07: exit 0, 7 passed (Director execution). CPython 3.12.13; numpy 2.2.6, scikit-learn 1.7.2, pytest 8.4.2. These are distinct environments, not a unified environment or 22 independent cases.

No environment creation, installs, lock generation or downloads. No committed dependency lock/requirements manifest exists: venv inventories are observations, not reproducible specifications. Do not use bare python/python3/pip; aliases may point to different interpreters.

## Local run (synthetic/read-only, loopback only)

```bat
poc\backend\.venv\Scripts\python.exe -m poc.backend.app --host 127.0.0.1 --port 8000
```

Optional explicit public ML export:

```bat
poc\backend\.venv\Scripts\python.exe -m poc.backend.app --host 127.0.0.1 --port 8000 --public-artifact C:/Users/thnh2k5/project-n3-10/poc/ml/public/anomalies.json
```

Open `http://127.0.0.1:8000/`; stop Ctrl+C. Fixed local artifact, no auth, writes or OpenSearch connection; never bind LAN. Default fixture and explicit ML export are distinct modes. Export is synthetic; source locator/window end/model versions can be unavailable. Keep evaluator reports/private labels outside serving.

## Offline serving ZIP

Build and smoke the reviewed allowlist offline (no installs/network):

```bat
poc\backend\.venv\Scripts\python.exe poc\tools\build_serving_artifact.py --build --smoke
```

The serving-only ZIP includes backend/frontend/contracts/public JSON, observed dependency snapshot, tests and run guide. It excludes venv/caches, evaluator/ML source, labels/private reports, QA evidence, secrets and research/history. `requirements.lock.txt` is versions-only, not hash-locked. Smoke extracts under `poc/dist/extracted-smoke`, executes included backend/frontend/QA tests with the existing backend interpreter, then starts loopback HTTP twice using extracted files and extracted ML public JSON (force-stops children; graceful CLI exit is NOT certified). This is not clean-environment reproducibility. Builder prints SHA-256, member list/hashes, CRC and source byte-equality. Hand exact path/hash to independent artifact QA; smoke is not independent QA or full acceptance. Local only; not published or deployed.

`offline_check.py --plan` remains a no-archive preflight.

## Readiness boundary

No Git repository/CI state found; Docker Engine unavailable. Clean backend environment recreation is unproven and not attempted offline; existing interpreter is smoke tool only. Live OpenSearch, resource fit, private-host/account custody/isolation, official data rights, T-PRE integrity/label-release and production controls remain blocked. No full-quality-gate PASS.

