# W08 Point-rule local preview runbook

## Current acceptance decision — 24/12/2026

The project user approved local point-rule scope B. Verify all 53 registered IDs, 52 scored rows, one missing-value row and zero alerts. Controls must produce exactly five alerts on the expected IDs, two log and three metric. Run the fresh-producer acceptance with:

```bat
"%N310_TEST_PYTHON%" -m pytest -q poc/tests/test_w08_qa_scope_b_v1.py --basetemp=poc/reports/scope-b-new-check
```

Choose a new basetemp per run. The two legacy cases retain their historical FAIL results. The user waived the next independent QA round. Current checks are owner verification. Sections below describe the earlier preview and its acceptance limitations.

Status: source-only local engineering preview, NOT release or full W08 acceptance. Registered default is synthetic and can legitimately flag zero rows. Positive controls are separate synthetic fixtures and require explicit `--point-rule-controls`; they are never merged into registered input. This rule-only recipe does not satisfy the unchanged legacy detector-lineage gate: the two old mandatory tests remain **FAIL/OPEN** (0/4 log and 0/7 metric-linked anomalies). Do not advertise full W08 pass or close the High gate.

## Offline prerequisites and launch

Reviewed target: Windows AMD64, CPython 3.12.13 already installed, and uv with these offline options (the current host reports uv 0.11.7). No Python/package downloads are permitted. The ZIP omits wheels; use an authorized external Windows AMD64 CPython 3.12 wheelhouse, e.g. project path `poc/reports/w08/resume-locks/wheelhouse/hashlock/`. Verify wheel bytes against `poc/deployment/w08/wheel-manifest.json` and the lock. External wheel licensing/redistribution is not established here. `pip` may be absent in an empty uv venv: use `uv pip`, not `python -m pip`.

Run from the **extracted archive root** (directory containing `poc/`), Windows `cmd.exe`; replace placeholders with existing paths. `ENV` must be a new empty environment. `N310_TEST_PYTHON` points at its Python executable and is used by the shipped Node identity test.

```bat
set "BASE=C:\path\to\extracted-root"
set "PY312=C:\path\to\existing\python-3.12\python.exe"
set "WHEELHOUSE=C:\path\to\authorized\wheelhouse"
set "ENV=%BASE%\.venv-w08"
cd /d "%BASE%"
uv --version
"%PY312%" --version
uv venv --offline --no-python-downloads --python "%PY312%" "%ENV%"
set "N310_TEST_PYTHON=%ENV%\Scripts\python.exe"
uv pip install --python "%N310_TEST_PYTHON%" --offline --no-index --find-links "%WHEELHOUSE%" --require-hashes --only-binary=:all: --no-cache -r "%BASE%/poc/deployment/w08/requirements-hashlocked.txt"
uv pip list --python "%N310_TEST_PYTHON%"
```

Stop if uv, Python, authorized wheelhouse, verified bytes, or a pinned wheel is missing; do not download or relax hashes. No `python -m pip` assumption.

```bat
"%N310_TEST_PYTHON%" -m poc.backend.app --host 127.0.0.1 --port 8000
```

Default routes serve the registered synthetic dataset. Controls are opt-in:

```text
"%N310_TEST_PYTHON%" -m poc.backend.app --host 127.0.0.1 --port 8000 --point-rule-controls
```

Use loopback only. No live OpenSearch or external data is bundled. Controls exist only in the separate `controls` run path.

## Producer behavior and experiments

The producer is `poc/ml/w08_point_rule.py`; its implemented CLI supports only `--positive-controls`. It has no new-ID, output-root, or clone option. Run IDs and paths are pinned by the selected config. Existing destinations are immutable: an exact match of all three expected files returns the existing run idempotently without rewriting; differing content, extra/missing files or an unsafe target is rejected. Do not invent arguments or edit config IDs. From extracted root, repeating the existing registered invocation is:

```bat
"%N310_TEST_PYTHON%" -m poc.ml.w08_point_rule
```

This targets the pinned registered ID. Repeating the same pinned input/config succeeds idempotently if the existing run exactly matches; a collision or unsafe target is rejected, not overwritten. This is not a new-output workflow. `--positive-controls` selects the distinct existing controls config, not a fresh run. A genuinely new experiment requires a reviewed producer/config change supporting and validating a separate unique output identity. Until then, new producer output is unsupported.

## Scope, tests and exclusions

Included are the API consumer, FE, schemas/config, ingestion normalization/loader, producer, registered 26-log/27-metric synthetic fixture, separate 6-log/5-metric controls fixture, and exactly three immutable files per run under `poc/reports/w08/point_rule/runs/{registered,controls}/<ID>/`. No private labels/evaluator, model, raw or derived PUBLIC_REAL data, secrets, wheel binaries or historical reports. Scanner is bounded AST and text checks, not universal DLP.

Run from extracted root, after setting `N310_TEST_PYTHON` as above:

```bat
"%N310_TEST_PYTHON%" -m pytest -q poc/tests/test_w08_point_rule_qa_contract.py poc/tests/test_w08_point_rule_backend.py poc/tests/test_w08_point_rule_frontend.py poc/tests/test_w08_point_rule_ml.py
node --test poc/tests/point_rule_identity.test.js
```

The Node test invokes the extracted interpreter via `N310_TEST_PYTHON`; do not substitute a source-checkout venv. Record both exits and case counts. The unchanged legacy High cases remain FAIL/OPEN, not passes:

- `poc/tests/test_w08_qa_e2e_lineage.py::test_w08_registered_fixture_has_detector_prediction_lineage[log]`
- `poc/tests/test_w08_qa_e2e_lineage.py::test_w08_registered_fixture_has_detector_prediction_lineage[metric]`

Validation is local/synthetic only. No browser certification, live storage, clean-environment dependency recreation, license determination, release, production, or full W08 acceptance is established by this preview.
