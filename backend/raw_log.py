"""Bounded BGL/Zookeeper line parsing before shared normalization/redaction.

Never retain BGL's benchmark label or Zookeeper's thread/address context.
"""
from datetime import datetime, timezone
import re

MAX_LINE_CHARS = 16_384
DATE = re.compile(r'\d{4}\.\d{2}\.\d{2}')
BGL_TIME = re.compile(r'\d{4}-\d{2}-\d{2}-\d{2}\.\d{2}\.\d{2}(?:\.\d{1,6})?')
ZK = re.compile(
    r'^(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3,6})'
    r'\s+-\s+(?P<severity>[A-Za-z]+)\s+\[(?P<context>.+?)\]\s+-\s+(?P<message>.+)$'
)
ZK_SERVICE = re.compile(r'(?:^|:)([A-Za-z_$][A-Za-z0-9_.$]*)(?:@\d+)?$')


def _shape(line):
    if len(line) > MAX_LINE_CHARS:
        return None, None
    fields = line.split(maxsplit=9)
    if (len(fields) == 10 and fields[1].isascii() and fields[1].isdigit()
            and len(fields[1]) <= 12 and DATE.fullmatch(fields[2])
            and BGL_TIME.fullmatch(fields[4])):
        return 'bgl', fields
    match = ZK.fullmatch(line)
    return ('zookeeper', match) if match else (None, None)


def detect_format(lines):
    kinds = {_shape(line)[0] for line in lines if line.strip()}
    kinds.discard(None)
    if len(kinds) > 1:
        raise ValueError('Mixed BGL/Zookeeper formats; upload each format as a separate file')
    if not kinds:
        raise ValueError('Unsupported .log format; expected BGL or Zookeeper log lines')
    return kinds.pop()


def parse_line(line, kind):
    detected, parsed = _shape(line)
    if detected != kind:
        raise ValueError('invalid-raw-log-line')
    try:
        if kind == 'bgl':
            # Field zero is a benchmark label. Deliberately never copy it.
            return dict(timestamp=datetime.fromtimestamp(int(parsed[1]), timezone.utc).isoformat(),
                        host=parsed[3], service=parsed[7], severity=parsed[8], message=parsed[9])
        # A timezone is absent from this format; keep the original wall-clock time.
        datetime.strptime(parsed['time'], '%Y-%m-%d %H:%M:%S,%f')
        stamp = parsed['time'].replace(' ', 'T', 1).replace(',', '.', 1)
        service = ZK_SERVICE.search(parsed['context'])
        return dict(timestamp=stamp, host=None,
                    service=service[1].replace('$', '.') if service else None,
                    severity=parsed['severity'], message=parsed['message'])
    except (ValueError, OverflowError, OSError):
        raise ValueError('invalid-timestamp') from None
