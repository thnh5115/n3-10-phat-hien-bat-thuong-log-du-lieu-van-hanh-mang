# N3.10 PoC run, test, and offline packaging guidance

## W08 upgrade preview — 28 December 2026

Current source is `6d0d362`. New archive `dist/n3.10-w08-upgrades-local-20261228.zip`
has SHA-256 `77eea1acb26371b00e8aecdce2b76f4f289038aa42f4aea8d8af357e88211e0d`.
[Upgrade result](reports/schedule/UPGRADES_W08_RESULT_20261228.md) records independent
source and exact-artifact QA. 209 Python tests, 22 Node, additional recovery/UI
QA and 188 live HTTP checks passed in the recorded scope. Browser390px/keyboard
acceptance remains pending because no browser is connected. Frozen model/protocol
are unchanged; W08 checklist stays95% pending C20. Services stopped; data retained.

Run the configured-source demo with `python -B -m poc.tools.demo_local --state-root
<new-absolute-project-state> --duration 180` using the selected project interpreter.
See [runbook](deployment/w08/PIPELINE_RUNBOOK.md) for receipt monitoring and release
checks. The launcher requires existing local OpenSearch configuration; the source
preview ZIP contains no binary or credential. The checkpoints below are historical.


## Current UI/LAB local preview — 27 December 2026

Use `dist/n3.10-ui-lab-local-20261227.zip`, SHA-256
`81f73bd62983e90ed69c86a45bfa8efa9ace36be7fdfb3db466dc97d7f6b7a96`.
[Current results](reports/schedule/UI_LAB_RESULT_20261227.md) and
[runbook](deployment/w08/PIPELINE_RUNBOOK.md) supersede the dated observations
below for this artifact. Independent exact-artifact QA: 207 pytest, 22 Node,
26 additional QA cases, 88 live HTTP checks and outage checks. New environment
uses 26 verified offline wheels. Owner browser verified replay and evidence.

Enable `/schedule` with `--schedule-local --schedule-lab`. It has durable
LOCAL_SQLITE jobs, structural reference templates, bounded groups and registered
PUBLIC_SYNTHETIC LAB links. Live OpenSearch explorer/B and the live receipt CLI
remain distinct from console SQLite ACKs. Frozen model/protocol are unchanged.
Sample data is retained and owned services stopped. C20/M08 remains partial.
This is a local preview, not full module or production acceptance.

The sections below are historical checkpoints with their original limitations.

## Current R2 — 27 December 2026

Use `dist/n3.10-w08-live-pipeline-local-20261227-r2.zip`, SHA-256
`5fdbde5d2536ba547d0dfbc3ffe6a019299b226f6b25d6ec254e84dc988f18fd`.
[R2 verification](reports/schedule/PIPELINE_R2_RESULT_20261227.md) records new
independent clean-environment, regression, live HTTP and outage checks for this
exact archive. Commit 89893df adds a five-second Uvicorn connection/task drain
timeout. This does not guarantee every process shutdown finishes in five seconds.
The prior package and its tests below remain historical. UI/LAB and monthly
acceptance gates remain open. Sample data is retained and owned services stopped.

## Current local pipeline update — 27 December 2026

The registered W08 B snapshot now supports verified live OpenSearch explorer reads,
bounded replay with actual bulk receipts, and browser ID/evidence checks. See
[the integration report](reports/schedule/PIPELINE_INTEGRATION_RESULT_20261227.md)
and [the pipeline runbook](deployment/w08/PIPELINE_RUNBOOK.md). The new package is
`dist/n3.10-w08-live-pipeline-local-20261227.zip`, SHA-256
`27acdaa0589fd39141c0eb60fcb1a4890c51330f93936a9dabeca9fb9dbc9dea`.
Independent exact-package QA recreated 26 pinned dependencies offline in a fresh
environment, passed 176 pytest cases and 5 Node cases, and verified live HTTP.
One physical-symlink test is explicitly excluded pending the Windows right.
Schedule UI/LAB workflows and learned-model integration remain outside this
accepted slice. Older readiness observations below are historical snapshots.
OpenSearch and test servers were stopped after verification, sample data retained.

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
