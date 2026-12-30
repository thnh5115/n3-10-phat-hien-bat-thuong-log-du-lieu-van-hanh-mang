# Click-to-select Explorer filters

Custom, W08 Explorer and W08 point-rule expose read-only `GET /filter-options`
under their existing API prefixes. Custom requires `source_id` and `stream`;
W08 Explorer uses `stream`; point-rule uses `dataset` and `stream` and retains
the Controls opt-in boundary. Results contain matching context, total row count,
distinct categorical values with counts, and aware timestamp min/max with
known/unknown counts. They contain no message bodies.

Custom metadata checks complete source retrieval (at most 5,000 records),
including row source/stream identity, before returning choices. Partial or
oversize results return 422; storage failure returns 503. Dropdowns become
unavailable on failure, rather than inventing fallback choices.

Severity, source, metric name and entity use native select controls populated
from the selected source. Choice counts describe the full source, before other
filters. Selecting a category applies filters and resets pagination. Keyword
search and numeric metric threshold remain available for their respective tasks.

Time ranges include all time, the final hour/day/week of the data, and manual
calendar selection in explicit UTC. Presets use the source's latest aware
timestamp rather than the current clock; the exclusive end includes that last
millisecond. Manual inputs serialize with `Z` and retain existing interval
validation. Unknown source timestamps never acquire a guessed timezone and
cannot enter time ranges. When all timestamps are unknown, time controls are
disabled with an explanation; other choices remain usable.

Context changes cancel old metadata requests and clear incompatible selections.
Binding and response-shape checks precede DOM updates. Refresh updates presets
and revokes stale time bounds when aware time becomes unavailable. Existing
normalizers, models, frozen producer identities and API comparison rules remain
unchanged. This is a local UI/API update; it does not certify a release artifact.
