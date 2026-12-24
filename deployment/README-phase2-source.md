# N3.10 Phase 2 source-local ZIP (limited synthetic mode)

Allowlisted source for a local, read-only synthetic FastAPI/dashboard smoke, ingestion and storage modules, public contracts, dataset license notices (not a rights grant), frontend and packaged backend API/security/frontend static tests. The default `poc.backend.app.create_app()` reads `poc/backend/fixtures/public_anomalies.json` from the ZIP. `PUBLIC_REAL` is **not runnable from this ZIP**: no real-data projection, ML predictions/model, public synthetic ML export or raw data is packaged. OpenSearch source modules are included, but no server/binaries/TLS material is included or run.

## Run after extraction

Use a Python 3.12 environment with the dependencies represented in `poc/backend/requirements.lock.txt` (a version snapshot, not a hash-locked clean-environment guarantee). From the extracted ZIP root, with that interpreter on PATH:

```text
python -m poc.backend.app --host 127.0.0.1 --port 8000
python -m pytest -q poc/tests/test_backend_api.py poc/tests/test_backend_security.py poc/tests/test_frontend_static.py -k "not test_ml_public_export_adapter_has_measured_synthetic_docs_without_private_fields and not test_ml_public_export_rejects_private_fields_before_projection"
```

The two explicitly deselected backend tests require `poc/ml/public/anomalies.json`, an ML-derived export intentionally absent from the archive; they remain available and runnable in the original development checkout. No test is silently counted as passing. Packaging verification compiles extracted Python, imports `poc.backend.app` from extraction in a fresh process, exercises both default fixture streams and details with FastAPI TestClient, then runs all other packaged backend API/security/frontend static cases with the existing backend virtual environment. Build does not install packages, launch a server, or start/stop OpenSearch.

The ZIP excludes all datasets/raw records, public-real derived projections, ML predictions/models/reports, private labels/evaluator, virtual environments, earlier archives, and binaries. Existing BGL research-only and NAB/MnDOT derivative redistribution permissions are not cleared merely by bundling license notices. Real-data reconstruction, final holdout/private custody, clean dependency rebuild, live TLS/OpenSearch and production acceptance require separate authorization and evidence. This archive is a source/fixture artifact, **not** a production release.
