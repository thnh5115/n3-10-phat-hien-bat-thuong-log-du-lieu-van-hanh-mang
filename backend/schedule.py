"""Opt-in, local-only durable replay of a registered synthetic snapshot."""
import hashlib
import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from poc.ingestion.w08_fixture import load_fixture

VERSION = 'schedule-local-v1'
CONFIG_VERSION = 'schedule-replay-v1'
SNAPSHOT = 'w08-synthetic-v1'
LIMITATIONS = ['local SQLite only; no OpenSearch', 'manual step or bounded CLI worker',
               'no shared authentication, ML accuracy, final labels or RCA certification']


class ReplayConflict(Exception):
    pass

class MissingJob(KeyError):
    """Only an absent persisted job is a client 404, not a callback failure."""

class RegisteredSourceUnavailable(Exception):
    """Registered fixture cannot be read or validated."""


@dataclass(frozen=True)
class ReplaySpec:
    snapshot_id: str
    idempotency_key: str
    speed: float

    def validate(self):
        if self.snapshot_id != SNAPSHOT or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', self.idempotency_key):
            raise ValueError('unregistered snapshot or invalid idempotency key')
        if type(self.speed) not in (float, int) or not math.isfinite(self.speed) or not 0 < self.speed <= 1000:
            raise ValueError('speed out of range')


def state_root(value, *, create=True):
    """Reject linked ancestors, repository internals and evidence before mkdir."""
    root = Path(value)
    project = Path(__file__).resolve().parents[1]
    workspace = project.parent
    # Worktrees reside inside the project's .n310-worktrees directory.
    if '.n310-worktrees' in workspace.parts:
        workspace = workspace.parents[workspace.parts[::-1].index('.n310-worktrees')]
    if not root.is_absolute() or '..' in root.parts or not root.resolve().is_relative_to(workspace.resolve()):
        raise ValueError('state root must be inside project')
    relative = root.relative_to(workspace)
    current = workspace
    for part in relative.parts:
        current = current / part
        if part.endswith(('.', ' ')) or ':' in part:
            raise ValueError('unsafe state path alias')
        if current.is_symlink() or current.is_junction():
            raise ValueError('linked state root component')
        if part.casefold() == '.git':
            raise ValueError('state root overlaps git metadata')
        # Includes the main checkout and sibling worktrees, not just this module's repo.
        if ((current.parent == project or (current.parent / '.git').exists()) and part.casefold() in
                ('fixtures', 'reports', 'contracts', 'frontend', 'ml', 'backend',
                 'ingestion', 'storage', 'tests', 'dist', 'public', 'tools', 'deployment',
                 'datasets', 'data_registry', '.phase2-opensearch')):
            raise ValueError('state root overlaps protected product or evidence')
    if root == workspace or root == project or (root / '.git').exists():
        raise ValueError('state root must not be a repository or workspace root')
    if root.exists() and not root.is_dir():
        raise ValueError('state root is not a directory')
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


class ReplayStore:
    def __init__(self, root, *, readonly=False):
        self.root = state_root(root, create=not readonly)
        self.db = self.root / 'schedule-v1.sqlite3'
        self.readonly = readonly
        if self.db.is_symlink():
            raise ValueError('unsafe database file')
        if readonly:
            return
        with self._connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS jobs (
                  job_id TEXT PRIMARY KEY, idem TEXT NOT NULL UNIQUE, spec TEXT NOT NULL,
                  snapshot_digest TEXT NOT NULL, run_id TEXT NOT NULL,
                  state TEXT NOT NULL, offset INTEGER NOT NULL DEFAULT 0,
                  acked INTEGER NOT NULL DEFAULT 0, quarantined INTEGER NOT NULL DEFAULT 0,
                  input_count INTEGER NOT NULL, error TEXT);
                CREATE TABLE IF NOT EXISTS rows (
                  job_id TEXT NOT NULL, position INTEGER NOT NULL, record_id TEXT NOT NULL,
                  payload TEXT NOT NULL, PRIMARY KEY(job_id, position));
                CREATE TABLE IF NOT EXISTS sink (
                  job_id TEXT NOT NULL, record_id TEXT NOT NULL, payload TEXT NOT NULL,
                  replay_time TEXT NOT NULL, PRIMARY KEY(job_id, record_id));
                CREATE TABLE IF NOT EXISTS quarantine (
                  job_id TEXT NOT NULL, record_id TEXT NOT NULL, reason TEXT NOT NULL,
                  PRIMARY KEY(job_id, record_id));
            ''')

    def _connect(self):
        con = (sqlite3.connect(self.db.as_uri()+'?mode=ro', uri=True, timeout=5) if self.readonly
               else sqlite3.connect(self.db, timeout=5))
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA busy_timeout=5000')
        return con

    @staticmethod
    def _job(row):
        return {'contract_version': VERSION, 'data_mode': 'SYNTHETIC', 'storage_backend': 'LOCAL_SQLITE',
                'job_id': row['job_id'], 'snapshot_id': SNAPSHOT, 'snapshot_digest': row['snapshot_digest'],
                'run_id': row['run_id'], 'config_version': CONFIG_VERSION,
                'speed': json.loads(row['spec'])['speed'], 'state': row['state'],
                'counts': {'input': row['input_count'], 'acked': row['acked'],
                           'quarantined': row['quarantined'], 'remaining': row['input_count'] - row['offset']},
                'error': row['error']}

    def create(self, spec):
        spec.validate()
        try:
            source = load_fixture()
        except ValueError as exc:
            raise RegisteredSourceUnavailable('registered fixture unavailable') from exc
        rows = source['log'] + source['metric']
        manifest = json.dumps({'manifest': source['manifest'], 'rows': rows}, sort_keys=True, allow_nan=False)
        digest = hashlib.sha256(manifest.encode()).hexdigest()
        config = json.dumps({'snapshot_id': spec.snapshot_id, 'speed': spec.speed,
                             'config_version': CONFIG_VERSION}, sort_keys=True)
        run_id = hashlib.sha256((digest + config).encode()).hexdigest()
        job_id = hashlib.sha256((run_id + '\0' + spec.idempotency_key).encode()).hexdigest()[:32]
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            existing = con.execute('SELECT * FROM jobs WHERE idem=?', (spec.idempotency_key,)).fetchone()
            if existing:
                if existing['spec'] != config or existing['snapshot_digest'] != digest:
                    raise ReplayConflict('idempotency key collision')
                return self._job(existing), False
            con.execute('INSERT INTO jobs(job_id,idem,spec,snapshot_digest,run_id,state,input_count) VALUES(?,?,?,?,?,?,?)',
                        (job_id, spec.idempotency_key, config, digest, run_id, 'queued', len(rows)))
            con.executemany('INSERT INTO rows VALUES(?,?,?,?)',
                            [(job_id, n, row['record_id'], json.dumps(row, sort_keys=True, allow_nan=False))
                             for n, row in enumerate(rows)])
            return self._job(con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone()), True

    def get(self, job_id):
        with self._connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone()
            return self._job(row) if row else None

    def verify_snapshot(self, job_id, spec):
        """Validate persisted identity, ordered input and progress before live reuse."""
        spec.validate()
        source=load_fixture()
        rows=source['log']+source['metric']
        manifest=json.dumps({'manifest':source['manifest'],'rows':rows},sort_keys=True,allow_nan=False)
        digest=hashlib.sha256(manifest.encode()).hexdigest()
        config=json.dumps({'snapshot_id':spec.snapshot_id,'speed':spec.speed,'config_version':CONFIG_VERSION},sort_keys=True)
        run=hashlib.sha256((digest+config).encode()).hexdigest()
        expected_id=hashlib.sha256((run+'\0'+spec.idempotency_key).encode()).hexdigest()[:32]
        with self._connect() as con:
            job=con.execute('SELECT * FROM jobs WHERE job_id=?',(job_id,)).fetchone()
            if job is None or job_id!=expected_id or any(job[k]!=v for k,v in
                    {'idem':spec.idempotency_key,'spec':config,'snapshot_digest':digest,'run_id':run,'input_count':len(rows)}.items()):
                raise ValueError('persisted replay identity mismatch')
            stored=con.execute('SELECT position,record_id,payload FROM rows WHERE job_id=? ORDER BY position',(job_id,)).fetchall()
            expected=[(i,r['record_id'],json.dumps(r,sort_keys=True,allow_nan=False)) for i,r in enumerate(rows)]
            if [tuple(r) for r in stored]!=expected:
                raise ValueError('persisted replay input mismatch')
            offset=job['offset']
            if type(offset) is not int or not 0<=offset<=len(rows) or job['state'] not in ('queued','running','paused','partial_failed','completed','cancelled'):
                raise ValueError('persisted replay progress invalid')
            ack={r['record_id']:p for i,rid,p in expected[:offset] for r in [rows[i]] if r['event_time'] is not None}
            quarantine={r['record_id']:'timezone-unknown' for r in rows[:offset] if r['event_time'] is None}
            actual=dict(con.execute('SELECT record_id,payload FROM sink WHERE job_id=?',(job_id,)))
            q=dict(con.execute('SELECT record_id,reason FROM quarantine WHERE job_id=?',(job_id,)))
            if (actual!=ack or q!=quarantine or job['acked']!=len(ack) or job['quarantined']!=len(quarantine)
                    or (job['state']=='completed')!=(offset==len(rows)) or job['state']=='queued' and offset):
                raise ValueError('persisted replay counts or sink mismatch')
            return self._job(job)

    def list(self):
        with self._connect() as con:
            return [self._job(row) for row in con.execute('SELECT * FROM jobs ORDER BY rowid DESC LIMIT 100')]

    def action(self, job_id, action):
        transitions = {'start': {'queued': 'running'},
                       'pause': {'running': 'paused'},
                       'resume': {'paused': 'running', 'partial_failed': 'running'},
                       'cancel': {'queued': 'cancelled', 'running': 'cancelled',
                                  'paused': 'cancelled', 'partial_failed': 'cancelled'}}
        if action not in transitions:
            raise ValueError('invalid action')
        with self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone()
            if row is None:
                raise MissingJob('job not found')
            state = transitions[action].get(row['state'])
            if state is None:
                raise ReplayConflict('invalid state transition')
            con.execute('UPDATE jobs SET state=?, error=NULL WHERE job_id=?', (state, job_id))
            return self._job(con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone())

    def sink_count(self, job_id):
        with self._connect() as con:
            return con.execute('SELECT COUNT(*) FROM sink WHERE job_id=?', (job_id,)).fetchone()[0]

    def quarantined(self, job_id):
        with self._connect() as con:
            return [dict(row) for row in con.execute('SELECT record_id,reason FROM quarantine WHERE job_id=?', (job_id,))]

    def next_delay(self, job_id):
        """Replay delay from comparable source clocks; never rewrite event_time."""
        with self._connect() as con:
            job = con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone()
            if job is None:
                raise MissingJob('job not found')
            if not job['offset']:
                return 0.0
            pair = con.execute('SELECT position,payload FROM rows WHERE job_id=? AND position IN (?,?) ORDER BY position',
                               (job_id, job['offset'] - 1, job['offset'])).fetchall()
            if len(pair) != 2:
                return 0.0
            times = [json.loads(row['payload'])['event_time'] for row in pair]
            if any(t is None for t in times):
                return 0.0
            previous, current = (datetime.fromisoformat(t) for t in times)
            if previous.utcoffset() is None or current.utcoffset() is None:
                return 0.0
            return max(0.0, (current - previous).total_seconds() / json.loads(job['spec'])['speed'])

    def step(self, job_id, max_records, *, acknowledge=None):
        if type(max_records) is not int or not 1 <= max_records <= 100:
            raise ValueError('max_records must be 1..100')
        try:
            with self._connect() as con:
                con.execute('BEGIN IMMEDIATE')
                job = con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone()
                if job is None:
                    raise MissingJob('job not found')
                if job['state'] != 'running':
                    raise ReplayConflict('job not running')
                batch = con.execute('SELECT * FROM rows WHERE job_id=? AND position>=? ORDER BY position LIMIT ?',
                                    (job_id, job['offset'], max_records)).fetchall()
                acked = quarantined = 0
                for item in batch:
                    payload = json.loads(item['payload'])
                    timestamp = payload.get('event_time')
                    try:
                        aware = timestamp is not None and datetime.fromisoformat(timestamp).utcoffset() is not None
                    except (TypeError, ValueError):
                        aware = False
                    if not aware:
                        con.execute('INSERT OR IGNORE INTO quarantine VALUES(?,?,?)',
                                    (job_id, item['record_id'], 'timezone-unknown'))
                        quarantined += 1
                        continue
                    if payload['record_id'] != item['record_id']:
                        raise RuntimeError('snapshot identity mismatch')
                    receipt = item['record_id'] if acknowledge is None else acknowledge(payload)
                    if receipt != item['record_id']:
                        raise RuntimeError('sink acknowledgment identity mismatch')
                    con.execute('INSERT OR IGNORE INTO sink VALUES(?,?,?,?)',
                                (job_id, item['record_id'], item['payload'], datetime.now(timezone.utc).isoformat()))
                    acked += 1
                offset = job['offset'] + len(batch)
                state = 'completed' if offset == job['input_count'] else 'running'
                con.execute('UPDATE jobs SET offset=?, acked=acked+?, quarantined=quarantined+?, state=? WHERE job_id=?',
                            (offset, acked, quarantined, state, job_id))
                return self._job(con.execute('SELECT * FROM jobs WHERE job_id=?', (job_id,)).fetchone())
        except (MissingJob, ReplayConflict):
            raise
        except Exception:
            with self._connect() as con:
                con.execute("UPDATE jobs SET state='partial_failed', error='local sink acknowledgment failed' "
                            "WHERE job_id=? AND state='running'", (job_id,))
            raise


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class CreateRequest(StrictModel):
    snapshot_id: str
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')
    speed: float = Field(gt=0, le=1000, allow_inf_nan=False)


class ActionRequest(StrictModel):
    action: str = Field(pattern=r'^(start|pause|resume|cancel|step)$')
    max_records: int | None = Field(default=None, ge=1, le=100)


def router_for(store, *, controls=False, derivations=None):
    router = APIRouter(prefix='/api/schedule/v1')

    def envelope(items):
        return {'contract_version': VERSION, 'data_mode': 'SYNTHETIC', 'items': items,
                'limitations': LIMITATIONS}

    def dataset_checked(dataset):
        if dataset == 'controls' and not controls:
            raise HTTPException(403, detail='Control dataset disabled')

    @router.get('/capabilities')
    def capabilities():
        try:
            return {**envelope([]), 'version': VERSION, 'storage_backend': 'LOCAL_SQLITE',
                    'snapshots': [{'snapshot_id': SNAPSHOT}],
                    **({'derived_identity':derivations.identities()} if derivations is not None else {})}
        except Exception:
            raise HTTPException(503, detail='Development derivation source unavailable') from None

    def derived_view(dataset, kind):
        dataset_checked(dataset)
        if derivations is None:
            raise HTTPException(503, detail='Development derivations disabled')
        try:
            return derivations.view(dataset,kind)
        except Exception:
            raise HTTPException(503, detail='Development derivation unavailable') from None

    @router.get('/replays')
    def jobs():
        try:
            return envelope(store.list())
        except (OSError, sqlite3.Error):
            raise HTTPException(503, detail='Local replay dependency unavailable') from None

    @router.post('/replays')
    def create(request: CreateRequest, response: Response):
        try:
            job, fresh = store.create(ReplaySpec(**request.model_dump()))
        except ReplayConflict:
            raise HTTPException(409, detail='Idempotency conflict') from None
        except ValueError:
            raise HTTPException(422, detail='Invalid snapshot') from None
        except (RegisteredSourceUnavailable, OSError, sqlite3.Error):
            raise HTTPException(503, detail='Registered local source unavailable') from None
        response.status_code = 202 if fresh else 200
        return job

    @router.get('/replays/{job_id}')
    def get(job_id: str):
        try:
            found = store.get(job_id)
        except (OSError, sqlite3.Error):
            raise HTTPException(503, detail='Local replay dependency unavailable') from None
        if found is None:
            raise HTTPException(404, detail='Not found')
        return found

    @router.post('/replays/{job_id}/actions')
    def action(job_id: str, request: ActionRequest):
        if request.action != 'step' and request.max_records is not None:
            raise HTTPException(422, detail='max_records only applies to step')
        try:
            return (store.step(job_id, request.max_records or 1) if request.action == 'step'
                    else store.action(job_id, request.action))
        except MissingJob:
            raise HTTPException(404, detail='Not found') from None
        except ReplayConflict:
            raise HTTPException(409, detail='Invalid job state') from None
        except (sqlite3.Error, OSError, RuntimeError, ValueError, KeyError):
            raise HTTPException(503, detail='Local replay dependency unavailable') from None

    @router.get('/templates')
    def templates(dataset: str = Query('registered', pattern='^(registered|controls|lab)$')):
        return derived_view(dataset,'templates')

    @router.get('/groups')
    def groups(dataset: str = Query('registered', pattern='^(registered|controls|lab)$')):
        return derived_view(dataset,'groups')

    @router.get('/related')
    def related(dataset: str = Query('registered', pattern='^(registered|controls|lab)$')):
        dataset_checked(dataset)
        if derivations is not None:
            return derived_view(dataset,'related')
        return {**envelope([]), 'dataset': dataset, 'related': [], 'reason': 'mapping-unavailable'}

    @router.get('/lab/records/{record_id}')
    def lab_record(record_id: str):
        if derivations is None:
            raise HTTPException(503, detail='Development lab disabled')
        try:
            row = derivations.record(record_id)
        except Exception:
            raise HTTPException(503, detail='Development lab unavailable') from None
        if row is None:
            raise HTTPException(404, detail='Not found')
        return row

    return router
