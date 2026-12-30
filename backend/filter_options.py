"""Public categorical choices and aware-time bounds, without message content."""
from collections import Counter
from datetime import datetime, timezone


def build_options(records, **binding):
    values = {}
    for field in ('severity', 'source_id', 'metric_name', 'entity'):
        counts = Counter()
        for row in records:
            value = (row.get('entity') or row.get('service') or row.get('host')) if field == 'entity' else row.get(field)
            if isinstance(value, str) and value:
                counts[value] += 1
        values[field] = [{'value': value, 'count': counts[value]}
                         for value in sorted(counts, key=lambda v: (v.casefold(), v))]
    times = []
    for row in records:
        try:
            stamp = datetime.fromisoformat(row['event_time'].replace('Z', '+00:00'))
            if stamp.utcoffset() is not None:
                times.append(stamp.astimezone(timezone.utc))
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
            pass
    return {**binding, 'total': len(records), 'values': values,
            'time': {'min': min(times).isoformat() if times else None,
                     'max': max(times).isoformat() if times else None,
                     'known': len(times), 'unknown': len(records) - len(times)}}
