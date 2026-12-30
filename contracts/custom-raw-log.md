# Direct BGL / Zookeeper .log uploads

`POST /api/custom-intake/v1/uploads` accepts `format=log`, `stream=log`, and a
safe `.log` filename, alongside existing JSONL/CSV. Format detection uses content,
not filenames. A file containing both formats or no recognizable line returns
422 before storage. Limits stay 2,000,000 UTF-8 bytes and 5,000 physical lines.

BGL: parse the ten-field LogHub-style layout. Discard the first benchmark-label
field entirely; convert Unix seconds to explicit UTC; retain node, component,
severity and message. The redundant printable clock is not used as a timezone.

Zookeeper: parse `YYYY-MM-DD HH:MM:SS,fff - LEVEL [context:Class@line] - message`
(3–6 fractional digits). Keep the naive source clock with timezone unknown;
never invent UTC or a host. Keep the class as service, translating Java nested
class `$` to `.` for the existing identifier contract; omit unrecognized class
identities. Thread names/addresses are not stored. Message and severity retain
their original semantics; B v1 severity aliases are not introduced.

Every accepted row passes the existing shared canonicalizer/redactor. Identity
uses the original upload text SHA256 and physical line locator. Blank lines are
skipped; malformed/oversized lines are quarantined by locator and safe reason,
without echoing raw content. Raw-line parsing is capped at 16,384 characters.
Source classification remains the user's explicit choice; format detection
does not claim licensing, authorization, incident truth or model accuracy.

The response adds `input_format` and `detected_log_format` (`bgl`, `zookeeper`,
or null for JSONL/CSV). Capabilities adds `log` and `raw_log_formats`. Existing
ACK checking, B v1/v2 summaries, Explorer, canonical export and exploratory ML
work with the normalized records. Existing frozen models/protocol are unchanged.

The file chooser accepts `.log`, selects the log stream, and shows the detected
parser in receipt details. After upload, use “Phân tích ML” to run the existing
exploratory analysis; uploading does not silently fit a new model.
