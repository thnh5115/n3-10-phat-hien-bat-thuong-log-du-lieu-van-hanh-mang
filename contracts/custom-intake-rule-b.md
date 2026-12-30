# Custom upload: W08 B log semantics

The opt-in `/api/custom-intake/v1` upload route and `/intake` UI apply the log
semantics of `w08-point-rule-v0.1` to custom data. This reuses the approved rule
definition in `w08-point-rule-config.json`, not the frozen W08 fixture identity
or its acceptance claims. Custom data remains in `n310-custom-*` / the explicitly
selected local store. Registered W08 producer/config/fixtures are unchanged.

For logs, compare `severity` case-sensitively: `ERROR`/`CRITICAL` produce
`flagged=true`; `INFO`/`WARN` produce `flagged=false`. Any other or missing value
produces `scoreable=false`, `status=not_scoreable`, `reason=unknown-severity`,
`flagged=null`. Message text is not a severity classifier. Unknown timezone is
preserved independently; it does not prevent this severity rule from running.
The component reports `method=rule_only` and `rule_version=w08-point-rule-v0.1`.
List, detail, SQLite filtering, OpenSearch filtering and exploratory ML's separate
rule component use these same semantics.

`POST /uploads` returns an additive `rule_summary` after full batch ACK.
Example count fields:

```json
{
  "scope": "upload",
  "method": "rule_only",
  "rule_version": "w08-point-rule-v0.1",
  "input": 8,
  "scored": 4,
  "not_scoreable": 4,
  "flagged": 2,
  "unflagged": 2
}
```

In addition to these fields, a real response contains `alerts`, the first
up to 50 flagged records in accepted input order, each with sanitized message,
record/source identity, source locator, time, evidence reference and `preview_rule`.
`alerts_truncated` is true when more alerts exist than are included. Counts cover
the entire accepted/ACKed upload, independently of the 50-record preview; they
exclude quarantine, skipped rows, duplicate locators and previously stored data.
`input=scored+not_scoreable` and `scored=flagged+unflagged`.
Incomplete ACK returns HTTP 503 without a success summary. Upload retries report
the same batch counts rather than accumulating previous uploads.

The UI renders the summary directly from the upload response before refreshing
sources/explorer. Unknown results receive an explicit unknown label, not a green
unflagged label. Zero flags do not imply normality. The explorer continues to
query the selected source across all its stored uploads.

Metric uploads keep `custom_preview_rule_only` and a default threshold of 100
(`>=`), with `rule_version=null`; custom metric names/units do not gain W08 B
metric acceptance. Query/ML metric thresholds remain configurable.

To load the edited source, restart the local backend using its existing operator
options (including `--custom-intake`) and reload `/intake`. No historical ZIP or
running server is silently replaced. This change has owner source/API/browser
verification; it is not an independent QA, package, release or production gate.
