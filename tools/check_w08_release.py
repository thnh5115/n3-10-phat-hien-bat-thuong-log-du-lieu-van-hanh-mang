"""Explicit safe packaged tests and demo HTTP contract; no private evaluator discovery."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import os
import hashlib
import re
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler
from poc.storage.w08_snapshot import NoRedirect
from poc.tools.build_pipeline_preview import BASE, EXTRA, UI_LAB, UPGRADES

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--base-url', help='optional running loopback demo for actual HTTP checks')
    a = p.parse_args()
    root = Path(__file__).resolve().parents[2]
    from poc.backend.schedule import state_root
    out = state_root(a.output)
    if any(out.iterdir()):
        p.error('Use a new empty report directory')
    files = (*BASE, *EXTRA, *UI_LAB, *UPGRADES)
    pins = {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in files}
    (out / 'source-hashes.json').write_text(json.dumps(pins, indent=2))
    env = dict(os.environ, N310_TEST_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE='1')
    tests = [n for n in (*BASE, *EXTRA, *UI_LAB, *UPGRADES) if n.startswith('poc/tests/test_') and n.endswith('.py')]
    if len(tests) != len(set(tests)):
        raise ValueError('Duplicate test selection')
    commands = [[sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--basetemp', str(out / 'temp'), '--junitxml', str(out / 'tests.xml'), *tests], ['node', '--test', 'poc/tests/point_rule_identity.test.js', 'poc/tests/schedule_ui.test.js']]
    for i, cmd in enumerate(commands):
        r = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=180)
        (out / f'check-{i}.json').write_text(json.dumps({'command': cmd, 'exit': r.returncode, 'stdout': r.stdout.decode('utf-8', 'replace'), 'stderr': r.stderr.decode('utf-8', 'replace')}, indent=2))
        r.check_returncode()
    if a.base_url:
        parsed = urlsplit(a.base_url)
        if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.path or parsed.query or parsed.fragment or parsed.username:
            p.error('Use a loopback HTTP origin')
        op = build_opener(ProxyHandler({}), NoRedirect())
        checks = []
        identities = {}
        for route in ['/health', '/api/schedule/v1/status', '/api/schedule/v1/pipeline'] + ['/api/schedule/v1/' + kind + '?dataset=' + ds for ds in ('registered', 'controls', 'lab') for kind in ('templates', 'groups', 'related')]:
            with op.open(a.base_url + route, timeout=15) as r:
                body = json.load(r)
                if route == '/health':
                    if not (body['storage_backend'] == 'OPENSEARCH' and body['data_mode'] == 'SYNTHETIC'):
                        raise ValueError('Release semantic check failed')
                elif route.endswith('/pipeline'):
                    if not (body['run_id'] == __import__('poc.backend.w08_point_rule', fromlist=['RUNS']).RUNS['registered'][0] and body['stage']=='completed' and body['job']['state']=='completed' and body['readback_verified'] is True and body['complete'] is True and (body['durable_acks'] == 52) and (body['job']['counts'] == dict(input=53, acked=52, quarantined=1, remaining=0))):
                        raise ValueError('Release semantic check failed')
                elif route.endswith('/status'):
                    if not body['contract_version'] == 'schedule-status-v1':
                        raise ValueError('Release semantic check failed')
                    quality=body['quality']
                    if len(quality)!=2 or len({q['record_id'] for q in quality})!=2 or any(not re.fullmatch('[a-f0-9]{64}',q['record_id']) or q['evidence_ref']!='w08-'+q['record_id'] or len(q['reasons'])!=1 for q in quality) or {q['reasons'][0] for q in quality}!={'timezone-unknown (replay quarantine)','missing-value (not scoreable)'} or body['counts']!={'input':53,'scored':52,'missing':1,'replay_eligible':52,'quarantined':1}:raise ValueError('Quality identity mismatch')
                    identities = body['components']
                    if not all((v['status'] == 'ready' for v in identities.values())):
                        raise ValueError('Release semantic check failed')
                else:
                    ds = route.split('dataset=')[1]
                    kind = route.split('/')[-1].split('?')[0]
                    if not (body['dataset'] == ds and body['run_id'] == identities[ds]['run_id'] and (body['source_binding'] == identities[ds]['source_binding']) and (body['data_mode'] == identities[ds]['data_mode'])):
                        raise ValueError('Release semantic check failed')
                    rows = body['related'] if kind == 'related' else body['items']
                    if not len(rows) == {'registered': {'templates': 26, 'groups': 0, 'related': 0}, 'controls': {'templates': 6, 'groups': 2, 'related': 0}, 'lab': {'templates': 4, 'groups': 0, 'related': 4}}[ds][kind]:
                        raise ValueError('Release semantic check failed')
                    if kind == 'templates':
                        if len({r['record_id'] for r in rows})!=len(rows) or any(not re.fullmatch('rec-[a-f0-9]{24}' if ds=='lab' else '[a-f0-9]{64}',r['record_id']) for r in rows):raise ValueError('Template IDs mismatch')
                        for row in rows:
                            with op.open(a.base_url + '/api/schedule/v1/record/' + ds + '/' + row['record_id'], timeout=15) as detail:
                                d = json.load(detail)
                                if not (d['record']['record_id'] == row['record_id'] and d['run_id'] == body['run_id']):
                                    raise ValueError('Release semantic check failed')
                if '?dataset=' in route and kind == 'groups' and (ds == 'controls'):
                    with op.open(a.base_url + '/api/w08/point-rule-v1/anomalies?dataset=controls&limit=100', timeout=15) as source:
                        expected_ids = {i['unit_id'] for i in json.load(source)['items']}
                    actual_ids = [i for g in rows for i in g['member_detection_ids']] + [u['detection_id'] for u in body['ungrouped']]
                    if not (len(actual_ids) == 5 and len(set(actual_ids)) == 5 and (set(actual_ids) == expected_ids)):
                        raise ValueError('Release semantic check failed')
                if '?dataset=' in route and kind == 'related' and (ds == 'lab'):
                    for row in rows:
                        if not (row['run_id'] == body['run_id'] and len(row['evidence_refs']) == 2):
                            raise ValueError('Release semantic check failed')
                        for ref in row['evidence_refs']:
                            with op.open(a.base_url + '/api/schedule/v1/record/lab/' + ref, timeout=15) as source:
                                evidence = json.load(source)
                                if not (evidence['record']['record_id'] == ref and evidence['run_id'] == body['run_id'] and (evidence['data_mode'] == 'PUBLIC_SYNTHETIC')):
                                    raise ValueError('Release semantic check failed')
                checks.append({'route': route, 'status': r.status, 'response_sha256': hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()})
        (out / 'http.json').write_text(json.dumps(checks, indent=2))
    if any((hashlib.sha256((root / n).read_bytes()).hexdigest() != h for n, h in pins.items())):
        raise ValueError('Source changed during checks')
    print('Selected product tests passed; independent exact-artifact QA still required')
if __name__ == '__main__':
    main()
