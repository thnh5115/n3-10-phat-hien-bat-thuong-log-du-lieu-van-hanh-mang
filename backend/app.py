"""Loopback-only, read-only FastAPI application over a fixed public artifact."""
import argparse
import json
import math
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ARTIFACT = Path(__file__).resolve().parent / 'fixtures' / 'public_anomalies.json'
FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'
CONTRACT_VERSION = 'mr-ta-dm-candidate-0.2.0'
PUBLIC_EXPORTS = Path(__file__).resolve().parents[1] / 'ml' / 'public'
REAL_EXPORTS = Path(__file__).resolve().parents[1] / 'public' / 'phase2'


def choose_public_artifact(value: str | None) -> Path:
    """Explicit CLI selection, only a direct public export; never an API path/URL."""
    if value is None:
        return ARTIFACT
    candidate = Path(value)
    if (not candidate.is_absolute() or candidate.is_symlink()
            or candidate.suffix != '.json' or not candidate.is_file()
            or not (candidate.parent.resolve() == PUBLIC_EXPORTS.resolve()
                    or (candidate.name == 'anomalies.json' and candidate.parent.resolve() == REAL_EXPORTS.resolve()))):
        raise ValueError('artifact must be a vetted local public JSON file')
    return candidate.resolve()


class PublicModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Window(PublicModel):
    start: str
    end: str | None

    @model_validator(mode='after')
    def bounded(self):
        start = datetime.fromisoformat(self.start)
        end = datetime.fromisoformat(self.end) if self.end is not None else None
        if start.tzinfo is None or (end is not None and (end.tzinfo is None or start >= end)):
            raise ValueError('window must be timezone-aware and ordered')
        return self


class Provenance(PublicModel):
    source: str
    locator: str
    quality_flags: list[str]


class IForest(PublicModel):
    score: float
    threshold: float
    comparator: str
    flagged: bool
    model_version: str | None

    @model_validator(mode='after')
    def decision(self):
        if self.comparator != '>' or not all(map(math.isfinite, (self.score, self.threshold))):
            raise ValueError('invalid IF component')
        if self.flagged != (self.score > self.threshold):
            raise ValueError('invalid IF decision')
        return self


class Rule(PublicModel):
    observed: float
    threshold: float
    comparator: str
    flagged: bool
    rule_version: str | None

    @model_validator(mode='after')
    def decision(self):
        if self.comparator != '>=' or not all(map(math.isfinite, (self.observed, self.threshold))):
            raise ValueError('invalid rule component')
        if self.flagged != (self.observed >= self.threshold):
            raise ValueError('invalid rule decision')
        return self


class Components(PublicModel):
    iforest: IForest
    rule: Rule


class Anomaly(PublicModel):
    unit_id: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')
    stream: str
    unit_kind: str
    method: str
    contract_version: str
    canonical_complete: bool
    flagged: bool
    window: Window
    components: Components
    evidence_refs: list[str]
    provenance: Provenance

    @model_validator(mode='after')
    def decision(self):
        if (self.stream not in ('log', 'metric') or self.unit_kind != 'window'
                or self.method != 'hybrid_or' or self.contract_version != CONTRACT_VERSION
                or self.canonical_complete is not False
                or self.flagged != (self.components.iforest.flagged or self.components.rule.flagged)
                or not self.evidence_refs):
            raise ValueError('invalid public detection contract')
        return self


def adapt_ml_public(payload: dict) -> list[dict]:
    """Strictly project the known synthetic ML public-export shape; never read a report."""
    if set(payload) != {'items', 'data_kind', 'canonical_complete'} or payload['data_kind'] != 'SYNTHETIC' or payload['canonical_complete'] is not False:
        raise ValueError('unsupported ML public export envelope')
    projected = []
    for doc in payload['items']:
        if type(doc) is not dict or set(doc) != {'unit_id', 'stream', 'event_time', 'flagged', 'components', 'evidence_refs', 'reason', 'canonical_complete', 'contract_version'}:
            raise ValueError('unknown ML public field')
        components = doc['components']
        if type(components) is not dict or set(components) != {'iforest', 'rule'}:
            raise ValueError('unknown ML component')
        ic, rc = components['iforest'], components['rule']
        if (type(ic) is not dict or set(ic) != {'score', 'score_direction', 'threshold', 'comparator', 'flagged'}
                or ic['score_direction'] != 'higher_is_more_anomalous'
                or type(rc) is not dict or set(rc) != {'observed', 'threshold', 'comparator', 'flagged'}
                or doc['reason'] != 'synthetic window; IF/rule component flags only'):
            raise ValueError('unsupported ML public components/reason')
        projected.append({
            'unit_id': doc['unit_id'], 'stream': doc['stream'], 'unit_kind': 'window',
            'method': 'hybrid_or', 'contract_version': doc['contract_version'],
            'canonical_complete': doc['canonical_complete'], 'flagged': doc['flagged'],
            'window': {'start': doc['event_time'], 'end': None},
            'components': {
                'iforest': {'score': ic['score'], 'threshold': ic['threshold'],
                            'comparator': ic['comparator'], 'flagged': ic['flagged'], 'model_version': None},
                'rule': {'observed': rc['observed'], 'threshold': rc['threshold'],
                         'comparator': rc['comparator'], 'flagged': rc['flagged'], 'rule_version': None}},
            'evidence_refs': doc['evidence_refs'],
            'provenance': {'source': 'synthetic-ml-public-export', 'locator': 'unavailable',
                           'quality_flags': ['source-locator-not-provided', 'window-end-not-provided']},
        })
    return projected


class RealComponent(PublicModel):
    score: float
    threshold: float
    comparator: str
    flagged: bool

    @model_validator(mode='after')
    def decision(self):
        if (self.comparator != '>' or not math.isfinite(self.score) or not math.isfinite(self.threshold)
                or self.flagged != (self.score > self.threshold)):
            raise ValueError('invalid real component')
        return self


class RealComponents(PublicModel):
    baseline: RealComponent
    iforest: RealComponent


class RealProvenance(PublicModel):
    source: str
    locator: str
    file_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    quality_flags: list[str]


class RealAnomaly(PublicModel):
    unit_id: str = Field(pattern=r'^(bgl_2k|nab_speed_7578)_[0-9]+$')
    source_id: str
    stream: str
    data_kind: str
    unit_kind: str
    method: str
    contract_version: str
    canonical_complete: bool
    flagged: bool
    event_time: str | None
    source_time: str
    components: RealComponents
    model_version: str = Field(pattern=r'^[0-9a-f]{64}$')
    evidence_refs: list[str]
    provenance: RealProvenance

    @model_validator(mode='after')
    def decision(self):
        from .real_public import FREEZE
        is_log = self.source_id == 'bgl_2k'
        parsed = datetime.fromisoformat(self.source_time)
        expected_flags = [] if is_log else ['timestamp-without-timezone', 'unit-unknown']
        if (self.source_id not in FREEZE or self.stream != ('log' if is_log else 'metric')
                or self.unit_kind != ('message' if is_log else 'metric_point')
                or self.data_kind != 'PUBLIC_REAL' or self.method != 'baseline_iforest_or'
                or self.contract_version != CONTRACT_VERSION or self.canonical_complete is not False
                or self.flagged is not True or not (self.components.baseline.flagged or self.components.iforest.flagged)
                or self.model_version != FREEZE[self.source_id][0]
                or self.provenance.source != self.source_id or self.provenance.quality_flags != expected_flags
                or self.provenance.file_sha256 != ('2a819ea540909db682005c9cf948387a40729b5c2e9f19d430e29ce704825496' if is_log else '15ba994384730cb5a2e6818f17ded1430b40d92eb7a08e5b1a48a445c8c350f6')
                or not self.provenance.locator.startswith('line:')
                or self.evidence_refs != [self.source_id + ':' + self.unit_id[len(self.source_id) + 1:]]
                or (is_log and (parsed.tzinfo is None or self.event_time != self.source_time))
                or (not is_log and (parsed.tzinfo is not None or self.event_time is not None))):
            raise ValueError('invalid real detection contract')
        return self


def load_public(path: Path = ARTIFACT) -> tuple[dict, ...]:
    """Never read private report paths in serving; reject unknown fields, not merely hide them."""
    if path.stat().st_size > 2_000_000:
        raise ValueError('public artifact exceeds size limit')
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result

    payload = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_keys,
                         parse_constant=lambda _: (_ for _ in ()).throw(ValueError('non-finite JSON')))
    if type(payload) is not dict or type(payload.get('items')) is not list or len(payload['items']) > 10000:
        raise ValueError('invalid public artifact envelope')
    if set(payload) == {'data_kind', 'contract_version', 'items'}:
        if payload['data_kind'] != 'PUBLIC_REAL' or payload['contract_version'] != CONTRACT_VERSION:
            raise ValueError('invalid real artifact version')
        docs = tuple(RealAnomaly.model_validate(doc).model_dump() for doc in payload['items'])
    else:
        if set(payload) == {'items', 'data_kind', 'canonical_complete'}:
            raw_docs = adapt_ml_public(payload)
        elif set(payload) == {'items'}:
            raw_docs = payload['items']
        else:
            raise ValueError('invalid public artifact envelope')
        docs = tuple(Anomaly.model_validate(doc).model_dump() for doc in raw_docs)
    ids = [doc['unit_id'] for doc in docs]
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate unit_id')
    return docs


def create_app(artifact_path: Path = ARTIFACT, *, query_client=None, point_rule_controls=False,
               schedule_local=False, schedule_state_root=None, w08_snapshot_reader=None, schedule_lab=False,
               pipeline_state_root=None, custom_intake=False, custom_store=None, custom_state_root=None) -> FastAPI:
    if schedule_lab and not schedule_local:
        raise ValueError('schedule lab requires schedule local')
    if w08_snapshot_reader is not None:
        original_reader = w08_snapshot_reader
        class ApprovedSnapshot:
            def read_fixture(self):
                from .w08_point_rule import load_run
                rows = original_reader.read_fixture()
                approved = load_run('registered')
                if any(json.dumps(rows[s], sort_keys=True) != json.dumps(approved['rows'][s], sort_keys=True) for s in ('log','metric')):
                    raise ValueError('Stored snapshot differs from approved producer')
                return rows
        w08_snapshot_reader = ApprovedSnapshot()
    docs = load_public(artifact_path) if query_client is None else ()
    visible = tuple(doc for doc in docs if doc['flagged'])
    real_mode = artifact_path.resolve().parent == REAL_EXPORTS.resolve() and artifact_path.name == 'anomalies.json'
    app = FastAPI(title='N3.10 local research PoC', docs_url=None, redoc_url=None, openapi_url=None)
    from .w08 import router_for
    app.include_router(router_for(() if w08_snapshot_reader is not None else docs, real_mode=real_mode,
                                  query_mode=query_client is not None, snapshot_reader=w08_snapshot_reader))
    from .w08_point_rule import router_for as point_rule_router
    from fastapi import Depends
    def registered_storage_gate(dataset: str = Query('registered')):
        if w08_snapshot_reader is not None and dataset == 'registered':
            try:
                w08_snapshot_reader.read_fixture()
            except Exception:
                raise HTTPException(503, detail='Registered W08 live storage unavailable') from None
    app.include_router(point_rule_router(controls=point_rule_controls),
                       dependencies=[Depends(registered_storage_gate)] if w08_snapshot_reader is not None else [])
    if schedule_local:
        from .schedule import ReplayStore, router_for as schedule_router
        state = schedule_state_root or Path(__file__).resolve().parents[2] / '.n310-schedule-state'
        if schedule_lab:
            from .derived import Derivations
            derived = Derivations(controls=point_rule_controls,snapshot_reader=w08_snapshot_reader)
        else:
            derived = None
        app.include_router(schedule_router(ReplayStore(state), controls=point_rule_controls,derivations=derived))
        if derived is not None:
            from .upgrade_status import router_for as upgrade_router
            app.include_router(upgrade_router(derived,pipeline_state_root,w08_snapshot_reader))
    if custom_intake:
        from .custom_intake import router_for as custom_intake_router
        if custom_store is not None:
            resolved_custom_store = custom_store
        else:
            from poc.storage.custom_intake import SqliteCustomStore
            cstate = custom_state_root or Path(__file__).resolve().parents[2] / '.n310-custom-intake-state'
            resolved_custom_store = SqliteCustomStore(cstate)
        app.include_router(custom_intake_router(resolved_custom_store))

    @app.get('/health')
    def health():
        if w08_snapshot_reader is not None:
            try:
                w08_snapshot_reader.read_fixture()
            except Exception:
                raise HTTPException(503, detail='W08 OpenSearch unavailable') from None
            return {'status':'ok','mode':'SYNTHETIC','data_mode':'SYNTHETIC','storage_backend':'OPENSEARCH'}
        if query_client is not None:
            try:
                query_client.query(limit=1)
            except Exception:
                raise HTTPException(503, detail='OpenSearch query unavailable') from None
            return {'status': 'ok', 'mode': 'public-real-opensearch', 'data_mode': 'PUBLIC_REAL'}
        return ({'status': 'ok', 'mode': 'public-real-file', 'data_mode': 'PUBLIC_REAL'} if real_mode
                else {'status': 'ok', 'mode': 'synthetic-local'})

    @app.get('/anomalies')
    def anomalies(stream: str | None = Query(None, pattern='^(log|metric)$'), limit: int = Query(20, ge=1, le=100)):
        if w08_snapshot_reader is not None:
            try:
                w08_snapshot_reader.read_fixture()
            except Exception:
                raise HTTPException(503, detail='W08 live storage unavailable') from None
            return {'items': []}  # Registered B has verified zero flagged records.
        if query_client is not None:
            try:
                return {'items': query_client.query(stream=stream, limit=limit)}
            except Exception:
                raise HTTPException(503, detail='OpenSearch query unavailable') from None
        return {'items': [doc for doc in visible if stream is None or doc['stream'] == stream][:limit]}

    @app.get('/anomalies/{unit_id}')
    def detail(unit_id: str):
        if w08_snapshot_reader is not None:
            raise HTTPException(404, detail='Not found')
        if query_client is not None:
            try:
                found = query_client.query(unit_id=unit_id, limit=1)
            except Exception:
                raise HTTPException(503, detail='OpenSearch query unavailable') from None
            if found:
                return found[0]
            raise HTTPException(404, detail='Not found')
        for doc in visible:
            if doc['unit_id'] == unit_id:
                return doc
        raise HTTPException(404, detail='Not found')

    @app.get('/')
    def index():
        path = FRONTEND / 'index.html'
        if not path.is_file():
            raise HTTPException(404, detail='Frontend unavailable')
        return FileResponse(path, media_type='text/html')

    @app.get('/static/{filename}')
    def static(filename: str):
        names = (
            ('app.js', 'styles.css', 'point-rule.js', 'shell.css', 'shell.js', 'custom-explore.js', 'filter-controls.js')
            + (('schedule.js', 'schedule.css', 'upgrade-status.js') if schedule_local else ())
            + (('intake.js', 'intake.css') if custom_intake else ())
        )
        if filename not in names:
            raise HTTPException(404, detail='Not found')
        path = FRONTEND / filename
        if not path.is_file():
            raise HTTPException(404, detail='Not found')
        return FileResponse(path, media_type='text/css' if filename.endswith('.css') else 'application/javascript')

    if schedule_local:
        @app.get('/schedule')
        def schedule_page():
            path = FRONTEND / 'schedule.html'
            if not path.is_file():
                raise HTTPException(404, detail='Schedule UI unavailable')
            return FileResponse(path, media_type='text/html')

    if custom_intake:
        @app.get('/intake')
        def intake_page():
            path = FRONTEND / 'intake.html'
            if not path.is_file():
                raise HTTPException(404, detail='Custom intake UI unavailable')
            return FileResponse(path, media_type='text/html')

    return app


# uvicorn poc.backend.app:app (also available for an ASGI test harness).
app = create_app()


def main():
    parser = argparse.ArgumentParser(description='N3.10 synthetic read-only local PoC')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--public-artifact', help='absolute vetted public JSON; default synthetic fixture')
    parser.add_argument('--opensearch-query', action='store_true', help='explicit TLS-backed real index query; requires configured endpoint')
    parser.add_argument('--w08-opensearch', action='store_true', help='verified local W08 snapshot in OpenSearch; no file fallback')
    parser.add_argument('--w08-ca-file', type=Path, help='operator-selected local CA file, never disables TLS validation')
    parser.add_argument('--w08-secret-file', type=Path, help='operator-selected protected credential file, not its value')
    parser.add_argument('--point-rule-controls', action='store_true', help='enable isolated synthetic positive-control read routes on loopback')
    parser.add_argument('--schedule-local', action='store_true', help='enable local SQLite replay routes and schedule UI')
    parser.add_argument('--schedule-lab', action='store_true', help='enable registered development templates/groups and PUBLIC_SYNTHETIC lab')
    parser.add_argument('--schedule-state-root', type=Path, help='local project-confined schedule state directory')
    parser.add_argument('--pipeline-state-root',type=Path,help='fixed operator-selected live pipeline journal')
    parser.add_argument('--custom-intake', action='store_true', help='enable opt-in loopback custom CSV/JSONL upload and explorer (/intake)')
    parser.add_argument('--custom-storage', choices=('sqlite', 'opensearch'), default='sqlite', help='explicit storage backend for --custom-intake (default sqlite; opensearch requires index role permission on n310-custom-*)')
    parser.add_argument('--custom-state-root', type=Path, help='local project-confined SQLite state root for custom intake when --custom-storage=sqlite')
    args = parser.parse_args()
    if args.host not in ('127.0.0.1', 'localhost', '::1'):
        parser.error('only loopback bind is allowed; LAN serving requires auth/TLS review')
    if not 1 <= args.port <= 65535:
        parser.error('port must be 1..65535')
    if args.schedule_state_root is not None and not args.schedule_local:
        parser.error('--schedule-state-root requires --schedule-local')
    if args.schedule_lab and not args.schedule_local:
        parser.error('--schedule-lab requires --schedule-local')
    if args.custom_state_root is not None and not args.custom_intake:
        parser.error('--custom-state-root requires --custom-intake')
    if args.custom_storage == 'opensearch' and not args.custom_intake:
        parser.error('--custom-storage=opensearch requires --custom-intake')
    if (args.w08_ca_file or args.w08_secret_file) and not args.w08_opensearch:
        parser.error('W08 connection files require --w08-opensearch')
    try:
        if args.w08_opensearch and (args.opensearch_query or args.public_artifact):
            parser.error('W08 and other source modes are mutually exclusive')
        if args.opensearch_query and args.public_artifact:
            parser.error('file and OpenSearch modes are mutually exclusive')
        custom_store = None
        if args.custom_intake and args.custom_storage == 'opensearch':
            from poc.storage.custom_intake import local_custom_opensearch_store
            custom_store = local_custom_opensearch_store(args.w08_ca_file, args.w08_secret_file)
        if args.w08_opensearch:
            from poc.storage.w08_snapshot import local_reader
            serving_app = create_app(w08_snapshot_reader=local_reader(args.w08_ca_file, args.w08_secret_file), point_rule_controls=args.point_rule_controls,
                                     schedule_local=args.schedule_local, schedule_state_root=args.schedule_state_root, schedule_lab=args.schedule_lab,
                                     pipeline_state_root=args.pipeline_state_root, custom_intake=args.custom_intake, custom_store=custom_store,
                                     custom_state_root=args.custom_state_root)
        elif args.opensearch_query:
            from poc.storage.query import reader_from_env
            serving_app = create_app(query_client=reader_from_env(), point_rule_controls=args.point_rule_controls,
                                     schedule_local=args.schedule_local, schedule_state_root=args.schedule_state_root, schedule_lab=args.schedule_lab,
                                     pipeline_state_root=args.pipeline_state_root, custom_intake=args.custom_intake, custom_store=custom_store,
                                     custom_state_root=args.custom_state_root)
        else:
            selected = choose_public_artifact(args.public_artifact)
            serving_app = create_app(selected, point_rule_controls=args.point_rule_controls,
                                     schedule_local=args.schedule_local, schedule_state_root=args.schedule_state_root, schedule_lab=args.schedule_lab,
                                     pipeline_state_root=args.pipeline_state_root, custom_intake=args.custom_intake, custom_store=custom_store,
                                     custom_state_root=args.custom_state_root)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(f'public source invalid: {type(exc).__name__}')
    import uvicorn
    uvicorn.run(serving_app, host=args.host, port=args.port, access_log=False,
                timeout_graceful_shutdown=5)


if __name__ == '__main__':
    main()
