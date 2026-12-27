"""Operator-scoped development derivations, separate from frozen ML recipes."""
import hashlib
import json
from pathlib import Path
from poc.backend.w08_point_rule import load_run
from poc.ingestion.pipeline import ingest_file
from poc.lab.derived import fit_templates, assign_templates, group_detections, correlate
from poc.lab.cli import generate

POC = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',',':')).encode()).hexdigest()


class Derivations:
    def __init__(self, controls=False, snapshot_reader=None):
        self.controls, self.snapshot_reader = controls, snapshot_reader

    def lab(self):
        registration = json.loads((POC/'fixtures/ml/schedule_lab_registration.json').read_text())
        data = generate(registration['seed'], count=registration['count'])
        if (registration['generator_version'] != 'schedule-lab-v1'
                or data['mapping']['digest'] != registration['mapping_digest']
                or digest(data) != registration['public_digest']):
            raise ValueError('unregistered development mapping')
        return data, registration

    def context(self, dataset):
        if dataset == 'lab':
            data, registration = self.lab()
            rows = {s:data[s+'s'] for s in ('log','metric')}
            return data['manifest']['run_id'], rows, [], digest(data['manifest']), 'PUBLIC_SYNTHETIC'
        if dataset not in ('registered','controls') or dataset=='controls' and not self.controls:
            raise ValueError('dataset unavailable')
        run = load_run(dataset)
        if dataset == 'registered' and self.snapshot_reader is not None:
            self.snapshot_reader.read_fixture()
        folder = 'w08' if dataset == 'registered' else 'w08_point_controls'
        rows = {}
        for stream in ('log','metric'):
            source = ('w08-' if dataset=='registered' else 'w08-control-')+stream
            batch = ingest_file(POC/'fixtures'/folder/(stream+'s.jsonl'),stream=stream,source_id=source,source_kind='SYNTHETIC')
            rows[stream] = [dict(r, source_revision=r['source_file_sha256'],entity_id=r['service']) for r in batch.records]
        return run['run_id'], rows, run['items'], digest(rows), 'SYNTHETIC'

    def identities(self):
        result = {}
        for dataset in ('registered','controls','lab'):
            if dataset=='controls' and not self.controls:
                continue
            run, rows, _, binding, _ = self.context(dataset)
            result[dataset] = {'run_id':run,'source_binding':binding}
        return result

    def view(self, dataset, kind):
        run, rows, items, binding, mode = self.context(dataset)
        base = {'contract_version':'schedule-local-v1','data_mode':mode,'dataset':dataset,
                'run_id':run,'source_binding':binding,'items':[], 'reason':None,
                'limitations':['development structural templates; frozen models unchanged']}
        if kind == 'templates':
            # Explicit operator reference view, never mutate public rows or frozen state.
            state = fit_templates([dict(r,split='reference') for r in rows['log']])
            base['items'] = assign_templates(rows['log'], state)
            base['reason'] = 'no-log-records' if not base['items'] else None
        elif kind == 'groups':
            by_id = {r['record_id']:r for stream in rows.values() for r in stream}
            detections = [dict(by_id[item['record_id']], detection_id=item['unit_id'],run_id=run,
                               method='rule_only',recipe_version='w08-point-rule-v0.1') for item in items]
            grouped = group_detections(detections,{'policy_version':'group-lab-v1','max_duration_seconds':300})
            base.update(items=grouped['groups'],ungrouped=grouped['ungrouped'],reason=None if grouped['groups'] else
                        'no-groupable-detections' if grouped['ungrouped'] else 'no-detections')
        elif kind == 'related':
            base['related'] = []
            base['reason'] = 'mapping-unavailable'
            if dataset == 'lab':
                data, registration = self.lab()
                linked = correlate(data['logs'],data['metrics'],data['mapping'],trusted_mapping_digests=frozenset([registration['mapping_digest']]))
                base.update(linked)
                base['related'] = [dict(r,evidence_refs=[r['log_ref'],r['metric_ref']],run_id=run) for r in linked['related']]
        else:
            raise ValueError('unknown derivation')
        return base

    def record(self, record_id):
        data, _ = self.lab()
        found = next((r for r in data['logs']+data['metrics'] if r['record_id']==record_id),None)
        return found
