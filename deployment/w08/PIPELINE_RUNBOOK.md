# W08 registered live pipeline

## Upgrade checkpoint — pending independent QA

The new source launcher requires the already configured source workspace:
`poc/backend/.venv/Scripts/python.exe -B -m poc.tools.demo_local --state-root <new-absolute-project-state> --duration 180`.
It checks readiness, runs the live receipt pipeline, serves /schedule and stops
only a node it started, retaining data. An existing managed node is retained.
The duration is bounded. This does not provision software or credentials.

`python -B -m poc.tools.check_w08_release --output <new-empty-project-directory>`
uses that selected interpreter, the explicit product test list, Node and source
hashes. Optional `--base-url http://127.0.0.1:<port>` checks the live demo routes.
For clean delivery, run from the new extract with the verified fresh interpreter
after source QA and build; this command alone is not independent artifact QA.

Expected demo: registered26templates/0groups; controls6templates/2groups plus
1unknown-timezone detection; LAB4pairs/8records. Live journal has52 durable ACKs
and fresh readback; console jobs remainLOCAL_SQLITE. Quality reasons and source
IDs are separately visible. Browser390px and keyboard checks remain required
for the newly added status panel/evidence links before acceptance.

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

The new UI/LAB preview additionally enables the separate console at /schedule:

```powershell
.venv/Scripts/python.exe -B -m poc.backend.app --host 127.0.0.1 --port 8002 --w08-opensearch --w08-ca-file <workspace-ca.pem> --w08-secret-file <protected-admin.secret> --point-rule-controls --schedule-local --schedule-lab --schedule-state-root <new-absolute-project-state-directory>
```

The console's replay jobs acknowledge LOCAL_SQLITE only. Its manual step never
claims an OpenSearch ACK. The separate run_w08_pipeline CLI above provides live
receipts. These two progress journals are deliberately distinct.

Registered structural templates use an explicit DEVELOPMENT reference view of
the registered log source. Controls use their own reference view and detector
IDs, never the registered dataset. Groups retain every detection either in a
bounded group or in ungrouped with a reason (including unknown timezone).
Neither changes the frozen model, recipe or existing point-rule projection.

The LAB selector uses PUBLIC_SYNTHETIC only. Its seed17/count4 public payload and
mapping are pinned in fixtures/ml/schedule_lab_registration.json. Four related
pairs resolve via /api/schedule/v1/lab/records/{record_id}. Registered/controls
have no registered mapping, so report mapping-unavailable. No RCA is inferred.
The file-only generator can write a new project-local folder (never overwrite):

```powershell
.venv/Scripts/python.exe -B -m poc.lab.cli generate --seed 17 --count 4 --output <new-folder-inside-extracted-poc>
```

Generated operator/expected.json remains separate from public data and serving.
Generated files, runtime databases, credentials, private evaluators and frozen
models are excluded from this source preview. Test both Node suites and all
packaged Python tests using a new workspace basetemp. A platform path test may
be skipped only with the actual result recorded, without weakening assertions.

No learned-ML same-input claim, final evaluation,
shared authentication, production certification or monthly acceptance follows.
Prior ZIPv2 QA does not certify this new archive. New artifact QA is required.
