# N3.10 W08 local explorer — `n310-w08-local-v1`

Reversible additive loopback-only prototype. Existing `/health`, `/anomalies`, `/anomalies/{unit_id}` unchanged. Not production, shared auth, live OpenSearch, authorized enterprise data or final holdout. No POST ingest/upload. Eight relevant routes: six new GET routes below plus two legacy anomaly GET routes; `/health` remains unchanged.

| GET | Response |
|---|---|
| `/api/w08/logs` | Paged sanitized synthetic logs |
| `/api/w08/logs/{record_id}` | Sanitized log record or 404 |
| `/api/w08/metrics` | Paged synthetic measurements (not anomaly scores) |
| `/api/w08/evidence/{ref}` | Registered safe record or explicit unavailable; unknown 404 |
| `/api/w08/anomalies` | Paged flagged anomalies from configured file; synthetic or PUBLIC_REAL |
| `/api/w08/anomalies/{unit_id}` | Flagged anomaly or 404 |
| `/anomalies` | Legacy `{items}` and original limit/stream behavior |
| `/anomalies/{unit_id}` | Legacy detail |

All new list envelopes: `{items, contract_version:'n310-w08-local-v1', data_mode, next_cursor:null|string, has_more:bool, total:int}`. `total` is exact filtered snapshot count, not page size. Default limit 20, maximum 100. Cursor is opaque base64url-encoded local position with filter/limit/version/snapshot fingerprint, NOT authenticated, encrypted or principal-bound. Filter/limit changes, malformed cursor or restarted changed snapshot => 422. Keep filter parameters identical for next page. Snapshot is captured at app creation; pagination excludes new writes until process restart. No concurrency mutation in this file-only prototype.

`/logs`: `source_id`, `start`, `end`, `keyword`, `severity`, `limit`, `cursor`. Fields: `record_id,source_id,event_time,source_time,severity,message_redacted,quality_flags,evidence_ref`. Keyword literal case-insensitive substring, max 128 chars; no DSL. `/metrics`: `source_id`, `metric_name`, `entity`, `start`, `end`, `limit`, `cursor`; fields: `record_id,source_id,metric_name,entity,event_time,source_time,value,unit,quality_flags,evidence_ref`. Values are finite floats or null explicit gap; unit string or null. `entity` is service identifier, not inferred physical asset. `/anomalies`: `stream=log|metric`, `source_id`, `start`, `end`, `limit`, `cursor`; item schema remains original anomaly object. For synthetic anomalies source filter matches `provenance.source`; real anomalies source filter matches `source_id`. No link between independent public anomaly sources and synthetic measurements.

All time filters use ISO 8601 timezone-aware instants and half-open `[start,end)`; invalid/naive or end<=start => 422. Unknown timezone records retain `event_time:null`, naive `source_time`, `timestamp-without-timezone` quality flag and are excluded whenever an aware time boundary is supplied; unfiltered lists retain them. No timezone or unit inference. Evidence `{available:bool,reason:null|string,record:allowlisted|null}`: synthetic log/metric refs resolve; registered anomaly refs without safe normalized lineage return `{available:false,reason:'safe-record-unavailable',record:null}`. Unregistered refs 404; neither path nor URL dereference. Details are not authorization controls: local-only scope; shared authentication/authorization/IDOR review remains blocked.

The W08 explorer in `--opensearch-query` mode returns 503 rather than falsely substituting fixtures or returning empty success. File `--public-artifact` mode can traverse all configured flagged anomalies while synthetic log/metric endpoints remain distinctly `SYNTHETIC`. Existing live-query reader rejects partial shards, timeout, malformed/duplicate JSON keys and duplicate hits as 503 on legacy routes; live OpenSearch launch remains HELD. No SLA/performance certification.

Operator-only bounded CLI (not HTTP import/replay lifecycle): from repository root run `poc/backend/.venv/Scripts/python.exe -m poc.ingestion.w08_fixture --fixture-id w08-synthetic-v1 --output ABSOLUTE_EXISTING_ISOLATED_DIR`. The only input is the registered `poc/fixtures/w08/{logs,metrics}.jsonl` synthetic fixture (26 log, 27 metric rows); pipeline byte/row caps 100000/100, normalizer redacts messages and derives stable record IDs. CLI emits sanitized JSONL and `manifest.json` with source digest, run_id and `input=accepted+quarantined+skipped+duplicates`. Re-run with identical files leaves contents unchanged; conflicting existing output rejected. No checkpoint, pause, resume or live sink ACK implemented. Do not use directories owned by other bots, public exports or historical archives as output.
