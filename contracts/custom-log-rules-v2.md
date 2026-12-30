# Custom log B v2.0 — engineering rules

Version `n310-custom-log-b-v2.0`, module `backend/log_rules_v2.py`. This is additive
to B v1, not a modification of W08, frozen model/protocol, or ML integration.
`RuleConfig` is immutable operator-side configuration; effective thresholds and
SHA256 of thresholds plus patterns are returned with every analysis. No remote
regex/config upload. Defaults are demonstrative engineering choices, not learned
or calibrated thresholds, and were chosen without accessing holdout labels.

Rules: exact B v1 ERROR/CRITICAL severity; explicit case-insensitive content
patterns connection refused/out of memory/unhandled exception/request timed out;
auth/login failure patterns restricted to exact service identifiers auth,
auth-service, authentication. INFO/WARN can therefore produce v2 content alerts.
No severity normalization or FATAL alias changes B v1 unknown-severity behavior.

Event rules use a trailing 300-second interval **(t-300s, t]** on explicit event
time converted to UTC. Group identity is source_kind + source_id + service + host;
at least one entity field is required. Missing/invalid/naive time is never guessed.
An invalid window cannot suppress a valid severity/content alert.

Failure means a severity or content rule flags. Rows with unknown severity and
no matched content have unknown failure state and are excluded from window
denominators/streaks. Streaks are thus over eligible rows, not proof that no
unobserved event interrupted the sequence. Empty/invalid messages do not count
as successes. Window rules are failure count >=3, consecutive eligible failures
>=3, failure ratio >=0.5 with >=5 eligible samples. Insufficient ratio samples
are exposed as unavailable, not an evaluated negative. Ratio is an absolute
fraction, not an increase against a learned historical baseline.

Out-of-order events are sorted by UTC event time then record_id. Equal timestamp
ordering is deterministic, not causal evidence. Identical duplicate identities
are counted once; conflicting identical IDs fail. Different file hashes/locators
are distinct events; semantic duplicates across files are not guessed.

Each record reports v1 separately, v2 alerts, unavailable reasons and status.
`flagged=true` if any v2 rule flags; otherwise null if any component is unavailable,
otherwise false. `partial` may include flagged rows. These counts overlap by
design; `flagged+unflagged+unknown=input` while `partial` is independent.

Alerts include rule_id/version, reason, observed value, comparator, threshold,
window bounds/group, up to five redacted evidence references with record IDs,
locators and source hashes. Evidence messages are capped at 240 characters with
an explicit truncation marker; no raw message is loaded. Up to 50 flagged records
appear in summaries. Repeated threshold matches are not incident grouping or
alert suppression.

POST `/api/custom-intake/v1/uploads`: additive `rule_v2_summary` for accepted,
ACKed log batch only; metric gets null. Existing `rule_summary` remains B v1.
GET `/api/custom-intake/v1/rules-v2?source_id=...&limit=50&offset=0`: evaluates
the complete currently stored source, at most 5000 records. Partial/oversize
source retrieval is rejected with 422, not silently analyzed as a complete source.
Pagination limit 1–100; windows are computed before pagination, without display
filters. Storage errors return 503. No data is changed by GET. The custom opt-in
and existing loopback boundary remain unchanged.

UI `/intake` shows v1 and v2 side by side after upload and in the recent-upload
panel. Source card → Thao tác khác & kỹ thuật → Kiểm tra B v2 theo nguồn evaluates
the full stored source. The existing Explorer remains B v1; the separate source
check/API avoids conflating v1 filters or paginated Explorer windows with v2.
Upload scope does not join prior files; source scope can join prior files only
inside the same group. Results are recomputed, not persistently stored alerts.

Limitations: heuristic English patterns can miss language variants or flag
negated text; no causal/RCA inference, silence detector, calibrated accuracy,
continuous streaming watermark, baseline drift detector or production claim.
Independent QA and any build/artifact gate remain outstanding.
