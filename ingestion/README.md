# Offline ingestion/storage candidate

Run from repository root with `poc/backend/.venv/Scripts/python.exe`:

```
python -m poc.ingestion.pipeline --input ABSOLUTE_LOCAL.csv --output ABSOLUTE_NORMALIZED.jsonl --quarantine ABSOLUTE_QUARANTINE.jsonl --stream log --source-id approved_id --source-kind SYNTHETIC
python -m poc.storage.opensearch --input ABSOLUTE_NORMALIZED.jsonl --index n310-logs
```

Supported local input: `.jsonl` (one JSON object per physical line) or `.csv` with header names `timestamp,message,host,service,severity,metric_name,value,unit,source_locator`. Metric requires `metric_name,value,unit`; log requires `message`; both require ISO-8601 timestamp. No URL, shell command, automatic unit/zero/timezone inference, or streaming enterprise connector. Naive ISO timestamp has `event_time=null`, `timezone_status=unknown`, and a quality flag; invalid/missing timestamp quarantined. Distinct physical locators preserve identical messages; an explicit duplicate `source_locator` within a file is counted as duplicate. File SHA-256 plus source ID and locator determines record ID; changing the file changes its record IDs. Quarantine contains only locator and generic reason; never put it in serving/public assets. Input is capped at 8 MB / 50k rows, storage bulk at 500 docs / 2 MB.

`VNPT_AUTHORIZED` requires `--authorized-local` and an independently authorized local file; this switch is a caller attestation only, not permission proof, enterprise access, or validation against VNPT data. `PUBLIC_REAL` likewise requires a human rights/revision/hash/notice decision before use. BGL/NAB upstream-specific parsers are NOT asserted because approved source samples and rights have not been handed off; use generic CSV/JSONL only for actual known-schema input. No official dataset selection or download occurs here.

Storage needs `N310_OPENSEARCH_URL=https://...` and optionally `N310_OPENSEARCH_USERNAME`, `N310_OPENSEARCH_PASSWORD`, `N310_OPENSEARCH_CA_FILE` in environment. TLS verification is mandatory; user/password are never printed. Create `n310-logs`, `n310-metrics`, `n310-anomalies` explicitly with their `poc/storage/mappings_*.json` on a DevOps-owned local endpoint before indexing. This module does not create/delete an index, configure auth/roles, or deploy a cluster. Each bulk item is checked; partial/fatal responses abort the run, with bounded retries only for transient codes. Acknowledged item count is not a durable whole-run checkpoint; consumers must not mark a run complete until full successful return and must handle previous partial acknowledgements by deterministic IDs. Mock-transport tests are not evidence of a live OpenSearch endpoint.

No public serving API imports these modules. Message redaction is a narrow key/value and email scrub, **not** a DLP guarantee; field allowlists drop all unknown source metadata, including labels. Sensitive source review/custody remains a separate gate before any real-data ingest or serving/search integration.
