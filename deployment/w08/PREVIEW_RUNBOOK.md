# N3.10 W08 Local Explorer Engineering Preview

**Engineering preview only — NOT a release.** This ZIP packages the local synthetic explorer slice after limited source/API/HTTP/browser QA. Mandatory High W08-QA-10 same-input detector E2E remains OPEN/FAIL (two required acceptance tests failed); no full W08 PASS is claimed. The ML diagnostic is `BLOCKED_INCOMPATIBLE_RECIPE`: no approved conversion of normalized log/metric records to the model's point/window feature units or thresholds. No model, freeze, prediction, threshold, or protocol was changed.

## Run locally

Use Python 3.12 and the package versions listed in `poc/backend/requirements.lock.txt`; those are pinned versions, **not** a hashlocked/reproducible dependency lock. Install dependencies only in a new isolated environment if authorized. From the extracted package root, run:

```text
python -m poc.backend.app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. The default mode is the bundled synthetic fixture. This is an in-process/local prototype; not shared-auth, production, or live OpenSearch evidence. Do not bind to LAN or enable live OpenSearch without the required approvals/configuration.

## Included data and known mismatch

The package includes 26 synthetic log and 27 synthetic measurement rows as the registered W08 fixture, with explicit quality handling for null values and unknown timezone. The default anomaly card fixture is a separate tutorial synthetic dataset from a different source than those measurements. It is intentionally disclosed, not linked or represented as detector output from the W08 measurements. Anomaly-to-W08 same-input lineage is **not established**. The independent PUBLIC_REAL anomaly export, raw observations and derived real-model predictions are excluded.

The additive W08 routes and versioned contract are in `poc/contracts/w08-local-v1.md`. Local fixture ingestion is operator-only and bounded; it is not a general import/replay service. Storage mappings/client code are included as source, but no OpenSearch server, credentials, environment, or live storage proof is included.

## Tests and explicit deselection

Portable tests in the archive cover the explorer, fixture ingestion, storage reader/batch contracts, API/static behavior, and pipeline/transport boundary. The build invocation explicitly deselects exactly these two tests (not silently):

- `test_public_real_anomalies_full_traversal_without_joining_measurements`
- `test_validated_duplicate_real_hits_are_rejected`

Both require `poc/public/phase2/anomalies.json`, the deliberately excluded PUBLIC_REAL derived prediction export. The first traverses its 208 records; the second reads a record from it to inject a duplicate hit. The synthetic default explorer and generic storage corruption controls remain selected. Therefore this package makes no PUBLIC_REAL integration or derived-prediction coverage claim. The two mandatory same-input detector E2E cases remain OPEN/FAIL and are not redefined as passing by this portable subset.

## Limitations

No private evaluator, labels, raw public dataset, derived real-model prediction, model, secret, environment, or historical report/archive is included. Dataset/license notices are included for context but do not grant additional redistribution rights. No clean-environment dependency hashlock, live OpenSearch, shared authorization, resource/SLA benchmark, final-label evaluation, release qualification, or production certification is provided. Scanner checks are bounded AST/text checks, not universal DLP.
