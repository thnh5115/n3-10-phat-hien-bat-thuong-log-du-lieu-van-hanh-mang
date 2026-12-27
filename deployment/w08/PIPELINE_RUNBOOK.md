# W08 registered live pipeline

This source preview uses the approved registered synthetic fixture and rule B.
It contains no credential, key, OpenSearch binary, private labels or model.
The existing external local OpenSearch node must already contain the registered
n310-logs/n310-metrics snapshots and its project CA and protected credential.
The separate controls dataset is opt-in and remains file-backed.

## Offline clean environment

Extract the new archive into a new workspace directory. From its root use an
existing CPython 3.12.13 and verified 26-wheel hashlocked project wheelhouse.

```powershell
uv venv --offline --no-python-downloads --python <existing-python.exe> .venv
uv pip install --python .venv/Scripts/python.exe --offline --no-index --no-cache --find-links <verified-wheelhouse> --require-hashes --only-binary=:all: -r poc/deployment/w08/requirements-hashlocked.txt
```

## Live dashboard from the extracted root

```powershell
.venv/Scripts/python.exe -B -m poc.backend.app --host 127.0.0.1 --port 8002 --w08-opensearch --w08-ca-file <workspace-ca.pem> --w08-secret-file <protected-admin.secret> --point-rule-controls
```

Only file references are arguments. Never pass or print the credential value.
Open the root page and select log/metric explorer. Each request reads the exact
registered snapshot over verified HTTPS, checks complete query/IDs/content,
and binds the approved producer ledger before returning data. Dependency or
identity failures return503. There is no successful file fallback in this mode.

## Bounded replay from the configured source workspace

```powershell
poc/backend/.venv/Scripts/python.exe -B -m poc.tools.run_w08_pipeline --state-root <new-absolute-project-state-directory>
```

This CLI uses the configured source workspace's local node and files. It scores
the registered53 rows using the existing recipe, bulk-ACKs52 timestamp-aware
records and quarantines one unknown-time replay record. One missing metric
remains not-scoreable separately. The full storage snapshot retains53 rows.
The SQLite journal records local progress, live receipt IDs/endpoint and the
immutable rule ledger. Existing local-only ACKs without live receipts are rejected.
Repeated completed live runs require matching receipts and a successful readback.

## Tests and current limits

Run all packaged pytest tests with a new basetemp inside the workspace, and run
Node point_rule_identity.test.js with N310_TEST_PYTHON bound to the new interpreter.
The historical Windows physical-symlink case requires the corresponding OS right.
Record a skip/deselection honestly if that right is unavailable.

Schedule assets and LAB integration remain outside this preview until their
source gates are resolved. No learned-ML same-input claim, final evaluation,
shared authentication, production certification or monthly acceptance follows.
Prior ZIPv2 QA does not certify this new archive. New artifact QA is required.
