"""Read-only schedule sources; generate a conservative evidence checklist.

No acceptance is inferred from dates, file presence, or historic test counts.
Never reads datasets, private evaluation, secrets, or distribution archives.
"""
import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'poc/reports/schedule'
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
ORIGINAL = 'N3.10_WEEK_02/02_Project_Management/N3.10_Project_Management.xlsx'
REBUILT = 'N3.10_W01-W06_REBUILT_2026-12-12/02_WEEK_02/N3.10_Project_Management.xlsx'
MASTER = 'MASTER_RESEARCH/N3.10_Master_Research_and_Implementation_Guide.docx'
STATUSES = {'DONE', 'PARTIAL', 'NOT_IMPLEMENTED', 'BLOCKED', 'NOT_DUE'}


def workbook(path):
    with ZipFile(path) as z:
        strings = []
        if 'xl/sharedStrings.xml' in z.namelist():
            strings = [''.join(n.itertext()) for n in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        rels = {n.attrib['Id']: n.attrib['Target'] for n in
                ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        result = {}
        for sheet in ET.fromstring(z.read('xl/workbook.xml')).find('s:sheets', NS):
            target = rels[sheet.attrib['{' + NS['r'] + '}id']]
            name = target.lstrip('/') if target.startswith('/') else 'xl/' + target
            rows = []
            for row in ET.fromstring(z.read(name)).findall('.//s:sheetData/s:row', NS):
                cells = {}
                for cell in row:
                    ref = cell.attrib['r']
                    node = cell.find('s:v', NS)
                    value = node.text if node is not None else ''
                    if cell.attrib.get('t') == 's':
                        value = strings[int(value)]
                    elif cell.attrib.get('t') == 'inlineStr':
                        value = ''.join(cell.find('s:is', NS).itertext())
                    cells[re.sub(r'\d', '', ref)] = value or ''
                rows.append({'row': int(row.attrib['r']), 'cells': cells})
            result[sheet.attrib['name']] = rows
        return result


def date_value(value):
    if re.fullmatch(r'\d+(\.\d+)?', value):
        return (datetime(1899, 12, 30) + timedelta(days=float(value))).date().isoformat()
    return datetime.fromisoformat(value).date().isoformat()


def run():
    # This is an initial extraction, never a refresh of a living acceptance matrix.
    targets = ('SCHEDULE_SOURCES.json', 'SCHEDULE_MATRIX.json',
               'SCHEDULE_MATRIX.csv', 'SCHEDULE_MATRIX.md')
    if any((OUT / name).exists() or (OUT / name).is_symlink() for name in targets):
        raise FileExistsError('initial schedule output already exists; preserve current assessment')
    originals, rebuilt = workbook(ROOT / ORIGINAL), workbook(ROOT / REBUILT)
    weeks = [r for r in originals['Roadmap 18 Weeks'] if re.fullmatch(r'W\d\d', r['cells'].get('A', ''))]
    wbs = [r for r in originals['WBS'] if re.fullmatch(r'N3-W\d\d', r['cells'].get('A', ''))]
    milestones = [r for r in originals['Milestones & Deliverables'] if re.fullmatch(r'[MG]\d\d', r['cells'].get('A', ''))]
    assert len(weeks) == 18 and len(wbs) == 14 and len(milestones) == 10
    by_week = {r['cells']['A']: r for r in rebuilt['Roadmap 18 Weeks'] if re.fullmatch(r'W\d\d', r['cells'].get('A', ''))}
    differences = []
    for r in weeks:
        c = r['cells']; other = by_week[c['A']]['cells']
        for column in ('B', 'C'):
            if date_value(c[column]) != date_value(other[column]):
                differences.append({'week': c['A'], 'column': column, 'original': c[column], 'rebuilt': other[column]})
    # Select actual text nodes, not Word property elements.
    with ZipFile(ROOT / MASTER) as z:
        xml = ET.fromstring(z.read('word/document.xml'))
        paragraphs = [''.join(t.text or '' for t in p.findall('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'))
                      for p in xml.findall('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')]
    modules = []
    for i, text in enumerate(paragraphs):
        m = re.fullmatch(r'(M\d\d)\. (.+)', text)
        if m:
            block = paragraphs[i:i + 40]
            done = next((s.split('Definition of Done:', 1)[1].strip() for s in block if 'Definition of Done:' in s), '')
            dependency = next((s.split('Module phụ thuộc:', 1)[1].strip() for s in block if 'Module phụ thuộc:' in s), '')
            if done:  # Ignore table-of-contents headings without a module DoD.
                modules.append({'id': m[1], 'name': m[2], 'acceptance': done, 'dependency': dependency})
    assert len(modules) == 22 and all(m['acceptance'] for m in modules)
    now = datetime.now().astimezone()
    snapshot = {'recorded_at': now.isoformat(), 'sources': {}, 'date_differences': differences,
                'wbs': wbs, 'weeks': weeks, 'milestones': milestones, 'modules': modules}
    for rel in (ORIGINAL, REBUILT, MASTER):
        snapshot['sources'][rel] = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
    rows = []

    def add(identifier, name, acceptance, due, files, evidence, status, missing, action, deps):
        assert status in STATUSES
        rows.append(dict(id=identifier, content=name, acceptance=acceptance, planned=due,
                         implementation=files, evidence=evidence, status=status,
                         missing=missing, next_action=action, dependencies=deps))

    wbs_status = {1: 'PARTIAL', 2: 'PARTIAL', 3: 'BLOCKED', 4: 'BLOCKED', 5: 'PARTIAL',
                  6: 'PARTIAL', 7: 'PARTIAL', 8: 'PARTIAL', 9: 'PARTIAL'}
    file_map = {1: 'PROJECT_STATE.md; TASKS.md; DECISIONS.md; poc/reports/',
                2: '02-requirements/; poc/contracts/', 3: 'poc/data_registry/; poc/ml/realdata/',
                4: 'poc/ml/realdata/; external authorized custody (not accessed)',
                5: 'poc/ingestion/; poc/storage/', 6: 'poc/ml/; poc/ml/realdata/',
                7: 'poc/backend/; poc/frontend/', 8: 'poc/storage/; poc/deployment/; poc/ingestion/',
                9: 'poc/tests/; poc/tools/; poc/reports/', 10: 'poc/ml/realdata/; versioned freeze preparation',
                11: 'poc/ml/realdata/; authorized prediction runner', 12: 'authorized external custodian runner',
                13: 'poc/reports/weekly/; poc/reports/w08/', 14: 'poc/dist/; poc/deployment/'}
    gaps = {1: 'Human actual/signoff not supplied; continuous monitoring', 2: 'Full module/API acceptance and approval chain incomplete',
            3: 'Final selected-source rights, approved units/KPI/protocol', 4: 'Authorized host/account/ACL, custodian and release permissions',
            5: 'Full import-job/checkpoint/retry lifecycle and live sink', 6: 'Templates/statistical baseline completeness and approved final protocol',
            7: 'Lifecycle/template/group/correlation/report screens; stack deviation remains explicit',
            8: 'OpenSearch live/persistence/resources; full replay and validated lab mapping',
            9: 'Latest artifact clean restore/browser and live storage; mandatory stage gates',
            10: 'Not due; T-PRE, rights/custody/KPI/protocol before new W13 freeze',
            11: 'Not due; frozen package and authorized blind prediction coverage',
            12: 'Not due; integrity then authorized private join/release, never developer holdout access',
            13: 'Not due formal reviews; human approval, reports and demo provenance',
            14: 'Not due; full manifest/restore/acceptance by authorized recipient'}
    inherited = 'Historical reports only; current owner verification pending: poc/reports/schedule/'
    for r in wbs:
        c = r['cells']; n = int(c['A'][-2:])
        add(c['A'], c['B'], c.get('H', ''), c.get('D', ''), file_map[n], inherited,
            wbs_status.get(n, 'NOT_DUE'), gaps[n], 'Implement/test allowed gap; record blocked authority separately', c.get('E', ''))
    today = now.date().isoformat()
    for r in weeks:
        c = r['cells']; start, end = date_value(c['B']), date_value(c['C'])
        future = start > today
        add('PERIOD-' + c['A'], c.get('D', ''), c.get('E', '') + '; ' + c.get('G', ''), start + ' / ' + end,
            c.get('F', ''), ORIGINAL + ':Roadmap 18 Weeks row' + str(r['row']),
            'NOT_DUE' if future else 'PARTIAL', 'Not future completion; historic human evidence/signoff not inferred',
            'Track each WBS; prepare future prerequisites without early final evaluation', c.get('F', ''))
    for r in milestones:
        c = r['cells']; wr = next(w['cells'] for w in weeks if w['cells']['A'] == c['B'])
        status = 'NOT_DUE' if date_value(wr['B']) > today else ('BLOCKED' if c['A'] == 'M08' else 'PARTIAL')
        add('GATE-' + c['A'], c['E'], c['E'] + '; authorized acceptance required', c['B'], c['D'], inherited,
            status, 'Stage evidence/signoff; M08 live/clean delivery unresolved', 'Do not self-approve milestone', c['D'])
    module_files = {1: 'poc/backend/app.py; poc/deployment/w08/', 2: 'poc/ingestion/pipeline.py',
                    3: 'poc/ingestion/pipeline.py; future frozen template parser', 4: 'poc/ingestion/pipeline.py',
                    5: 'poc/ingestion/pipeline.py; poc/backend/w08.py', 6: 'poc/storage/opensearch.py',
                    7: 'poc/ml/realdata/; poc/ml/', 8: 'poc/ml/w08_point_rule.py; poc/ml/',
                    9: 'poc/ml/realdata/', 10: 'poc/ml/realdata/', 11: 'poc/ml/realdata/',
                    12: 'poc/backend/real_public.py; poc/backend/w08_point_rule.py',
                    13: 'poc/backend/w08.py; poc/backend/w08_point_rule.py', 14: 'pending owner discovery',
                    15: 'poc/backend/app.py; poc/backend/w08.py', 16: 'poc/frontend/',
                    17: 'pending owner discovery', 18: 'poc/fixtures/; synchronized generator missing',
                    19: 'pending owner discovery', 20: 'poc/ml/realdata/; private custodian outside serving',
                    21: 'poc/tests/; poc/reports/', 22: 'poc/deployment/'}
    for m in modules:
        n = int(m['id'][1:]); status = 'PARTIAL'
        if n in (14, 17, 19):
            status = 'NOT_IMPLEMENTED'
        if n in (6, 22):
            status = 'BLOCKED'
        if n == 20:
            status = 'NOT_DUE'
        due = 'W16 (W13 freeze prerequisite)' if n == 20 else 'W08 slice; W10-W12 full per traceability'
        add('MODULE-' + m['id'], m['name'], m['acceptance'], due, module_files[n], inherited,
            status, 'Full DoD not yet evidenced; scope/local/provenance restrictions apply',
            'Use owner source discovery and exact acceptance tests; reuse working modules', m['dependency'])
    trace = (ROOT / 'poc/reports/w08/W08_REQUIREMENT_TRACEABILITY.md').read_text(encoding='utf-8')
    for line in trace.splitlines():
        parts = [p.strip() for p in line.split('|')]
        if len(parts) >= 7 and re.match(r'BRQ-\d\d;', parts[1]):
            identifier = parts[1].split(';')[0]
            add(identifier, parts[1], parts[6], parts[6], parts[2], parts[4], 'PARTIAL', parts[5],
                'Reconcile latest source/owner evidence; no inherited PASS as fresh result', parts[3])
    expected = 14 + 18 + 10 + 22 + 14
    assert len(rows) == expected and len({r['id'] for r in rows}) == expected
    OUT.mkdir(parents=True, exist_ok=True)
    for name, obj in [('SCHEDULE_SOURCES.json', snapshot), ('SCHEDULE_MATRIX.json', rows)]:
        (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    with (OUT / 'SCHEDULE_MATRIX.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    header = ('# N3.10 — Toàn bộ lịch và checklist nghiệm thu\n\n'
              'Generated source audit: ' + now.isoformat() + '. Initial conservative assessment, not final acceptance.\n'
              'Authority: current user confirms original18-period calendar; original workbook dates prevail; rebuilt candidate is a cross-check. '
              'Master modules/implementation details are proposals adopted only within the authorized local scope. '
              'Workbook mentor/signoff/Actual cells remain unchanged. WBS, periods, milestones, modules and BRQ are separate namespaces, not progress percentages.\n'
              'No DONE from historic reports alone. NOT_DUE does not waive rights/custody/safety prerequisites. '
              'W14/W15 have no mandatory implementation deliverable. Source inventories are not QA. '
              'Owner reports will be integrated by Director into this checklist after handoff.\n\n')
    fields = list(rows[0])
    def safe(value):
        return str(value).replace('|', '/').replace('\n', ' ')
    table = '| ' + ' | '.join(fields) + ' |\n| ' + ' | '.join(['---'] * len(fields)) + ' |\n'
    table += '\n'.join('| ' + ' | '.join(safe(r[f]) for f in fields) + ' |' for r in rows)
    (OUT / 'SCHEDULE_MATRIX.md').write_text(header + table + '\n', encoding='utf-8')
    print(json.dumps({'recorded_at': snapshot['recorded_at'], 'rows': len(rows), 'wbs': len(wbs),
                      'periods': len(weeks), 'milestones': len(milestones), 'modules': len(modules),
                      'brq': len(rows) - 64, 'calendar_differences': differences,
                      'outputs': str(OUT)}, ensure_ascii=False))


if __name__ == '__main__':
    run()