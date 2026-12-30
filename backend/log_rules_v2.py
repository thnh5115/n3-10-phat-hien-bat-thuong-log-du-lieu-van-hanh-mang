"""Bounded custom log rules, independent of frozen models and W08 v1."""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

from poc.storage.custom_intake import evaluate_preview_rule

VERSION = 'n310-custom-log-b-v2.0'


@dataclass(frozen=True)
class RuleConfig:
    window_seconds: int = 300
    failure_count: int = 3
    consecutive_failures: int = 3
    ratio_min_samples: int = 5
    error_ratio: float = 0.5

    def validate(self):
        for key in ('window_seconds', 'failure_count', 'consecutive_failures', 'ratio_min_samples'):
            value = getattr(self, key)
            if type(value) is not int or not 1 <= value <= 86400:
                raise ValueError('invalid rule configuration')
        if type(self.error_ratio) not in (int, float) or not 0 < self.error_ratio <= 1:
            raise ValueError('invalid ratio configuration')


# Fixed bounded patterns over already-redacted text, not client-supplied regex.
PATTERNS = (
    ('content-error', None, r'\b(?:connection refused|out of memory|unhandled exception|request timed out)\b'),
    ('auth-failure', frozenset({'auth', 'auth-service', 'authentication'}),
     r'\b(?:login failed|authentication failed|invalid credentials)\b'),
)
COMPILED = [(rid, services, re.compile(pattern, re.I)) for rid, services, pattern in PATTERNS]


def analyze(records, config=RuleConfig(), *, scope='upload'):
    config.validate()
    if len(records) > 5000:
        raise ValueError('v2 scope exceeds 5000 records')
    config_body = {'thresholds': asdict(config), 'patterns': [
        {'id': rid, 'services': sorted(services) if services else None, 'pattern': pattern}
        for rid, services, pattern in PATTERNS]}
    config_hash = hashlib.sha256(json.dumps(config_body, sort_keys=True).encode()).hexdigest()
    unique = {}
    duplicates = 0
    for row in records:
        if row.get('stream') != 'log' or not row.get('record_id'):
            raise ValueError('v2 requires identified log records')
        key = (row.get('source_kind'), row.get('source_id'), row['record_id'])
        if key in unique:
            if unique[key] != row:
                raise ValueError('conflicting duplicate identity')
            duplicates += 1
        else:
            unique[key] = row
    rows = [unique[key] for key in sorted(unique, key=lambda k: tuple(str(x) for x in k))]
    result, groups = [], defaultdict(list)

    def evidence(row):
        ref = {k: row.get(k) for k in ('record_id', 'source_id', 'source_kind', 'source_locator',
                'source_file_sha256', 'event_time', 'severity', 'message_redacted', 'service', 'host')}
        message = ref.get('message_redacted')
        if isinstance(message, str):
            ref['message_truncated'] = len(message) > 240
            ref['message_redacted'] = message[:240]
        return ref

    def alert(item, row, rid, reason, observed, threshold, window=None, refs=None, evidence_total=None):
        count = evidence_total if evidence_total is not None else len(refs) if refs is not None else 1
        item['alerts'].append(dict(rule_id=rid, rule_version=VERSION, reason=reason,
            observed=observed, comparator='in' if rid == 'severity' else 'match' if rid.startswith(('content', 'auth')) else '>=',
            threshold=threshold, window=window, evidence=(refs or [evidence(row)])[:5],
            evidence_count=count, evidence_truncated=count > 5))

    for row in rows:
        v1 = evaluate_preview_rule(row)
        item = dict(record_id=row['record_id'], source_id=row.get('source_id'),
                    v1=v1, rule_version=VERSION, alerts=[], unavailable=[])
        result.append(item)
        if v1['flagged'] is True:
            alert(item, row, 'severity', 'severity ERROR/CRITICAL', row.get('severity'), ['ERROR', 'CRITICAL'])
        elif not v1['scoreable']:
            item['unavailable'].append('unknown-severity')
        message = row.get('message_redacted')
        matched = False
        if not isinstance(message, str) or not message.strip():
            item['unavailable'].append('missing-message')
        else:
            for rid, services, pattern in COMPILED:
                match = pattern.search(message) if services is None or row.get('service') in services else None
                if match:
                    matched = True
                    alert(item, row, rid, 'matched explicit redacted-message pattern', match.group(0), pattern.pattern)
        failure = v1['flagged'] is True or matched
        try:
            time = datetime.fromisoformat(row['event_time'].replace('Z', '+00:00'))
            if time.utcoffset() is None or row.get('timezone_status') == 'unknown':
                raise ValueError()
            time = time.astimezone(timezone.utc)
            time - timedelta(seconds=config.window_seconds)
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
            item['unavailable'].append('window:unknown-or-invalid-timezone')
            time = None
        if not row.get('source_id') or not row.get('source_kind') or not (row.get('service') or row.get('host')):
            item['unavailable'].append('window:missing-source-or-entity')
        elif time is not None:
            if not v1['scoreable'] and not matched:
                item['unavailable'].append('window:unknown-failure-state')
            elif 'missing-message' in item['unavailable'] and not failure:
                item['unavailable'].append('window:unknown-failure-state')
            else:
                group = tuple(row.get(k) for k in ('source_kind', 'source_id', 'service', 'host'))
                groups[group].append((time, row['record_id'], row, item, failure))
    for group, events in groups.items():
        history = deque()
        for time, rid, row, item, failure in sorted(events, key=lambda e: (e[0], e[1])):
            lower = time - timedelta(seconds=config.window_seconds)
            while history and history[0][0] <= lower:
                history.popleft()
            history.append((time, row, failure))
            failures = [event for event in history if event[2]]
            streak = []
            for event in reversed(history):
                if not event[2]:
                    break
                streak.append(event)
            window = dict(start_exclusive=lower.isoformat(), end_inclusive=time.isoformat(),
                          seconds=config.window_seconds, group=dict(zip(
                              ('source_kind', 'source_id', 'service', 'host'), group)))
            item['window_samples'] = len(history)
            if len(history) < config.ratio_min_samples:
                item['unavailable'].append('error-ratio:insufficient-samples')
            for rule_id, observed, threshold, samples in (
                ('failure-count', len(failures), config.failure_count, failures),
                ('failure-streak', len(streak), config.consecutive_failures, list(reversed(streak))),
                ('error-ratio', len(failures) / len(history), config.error_ratio, list(history)),
            ):
                if rule_id == 'error-ratio' and len(history) < config.ratio_min_samples:
                    continue
                if observed >= threshold:
                    alert(item, row, rule_id, 'event-time window threshold reached', observed,
                          threshold, window, [evidence(event[1]) for event in samples[-5:]], len(samples))
    for item in result:
        item['status'] = 'partial' if item['unavailable'] else 'scored'
        item['flagged'] = True if item['alerts'] else None if item['unavailable'] else False
    flagged = sum(item['flagged'] is True for item in result)
    return dict(rule_version=VERSION, method='rule_only', canonical_complete=False, scope=scope,
                config=config_body, config_sha256=config_hash, input=len(rows), duplicates=duplicates,
                flagged=flagged, unflagged=sum(item['flagged'] is False for item in result),
                unknown=sum(item['flagged'] is None for item in result),
                partial=sum(item['status'] == 'partial' for item in result), items=result,
                limits=['bounded current scope, no cross-upload continuity in upload summary',
                        'absolute error ratio, not a learned increase over baseline',
                        'patterns are literal heuristics; negation/context may cause false alerts',
                        'equal timestamps ordered by record_id; streak is deterministic, not proven causality'])


def summary(analysis):
    flagged = [item for item in analysis['items'] if item['flagged'] is True]
    reasons = defaultdict(int)
    for item in analysis['items']:
        for reason in item['unavailable']:
            reasons[reason] += 1
    return {k: v for k, v in analysis.items() if k != 'items'} | {
        'alerts': flagged[:50], 'alerts_truncated': len(flagged) > 50,
        'unavailable_reasons': dict(reasons)}
