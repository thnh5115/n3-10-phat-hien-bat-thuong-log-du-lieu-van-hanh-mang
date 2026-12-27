"""Bounded registered replay -> OpenSearch ACK -> immutable rule ledger.

Run only against the already initialized, registered local synthetic snapshot.
The one unknown-time record stays in quarantine and is not replayed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import ssl
from urllib.request import build_opener, ProxyHandler, HTTPSHandler

from poc.backend.schedule import ReplayStore, ReplaySpec
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import ROOT, REGISTERED
from poc.ml.w08_point_rule import score, load_config, validate_rows, canonical, digest, RECIPE, CONTRACT
from poc.storage.w08_snapshot import local_reader, NoRedirect
from poc.storage.opensearch import OpenSearchWriter
from poc.storage.pipeline_journal import PipelineJournal, pipeline_lock


def run(root):
    store=ReplayStore(Path(root))
    with pipeline_lock(store.root):
        return run_locked(root)


def run_locked(root):
    reader = local_reader()
    rows = reader.read_fixture()  # No overwrite of foreign/partial data.
    normalized = validate_rows(rows, ROOT.parents[1]/'contracts/w08-point-rule-config.json')
    # Same ID calculation as the approved producer, with unchanged source/config.
    config = load_config(False)
    config_sha = digest((ROOT.parents[1]/'contracts/w08-point-rule-config.json').read_bytes())
    run_id = digest(canonical({'config_sha256':config_sha,'normalized_sha256':normalized,'recipe_id':RECIPE,'contract_version':CONTRACT}))
    ledger, public, counts = score(rows, config, run_id)
    store = ReplayStore(Path(root))
    job, _ = store.create(ReplaySpec('w08-synthetic-v1','pipeline-v1',1000.0))
    job=store.verify_snapshot(job['job_id'],ReplaySpec('w08-synthetic-v1','pipeline-v1',1000.0))
    with sqlite3.connect(store.db) as con:
        con.execute('CREATE TABLE IF NOT EXISTS pipeline_receipts(job_id TEXT PRIMARY KEY, endpoint TEXT NOT NULL, record_ids TEXT NOT NULL)')
        receipt = con.execute('SELECT endpoint,record_ids FROM pipeline_receipts WHERE job_id=?',(job['job_id'],)).fetchone()
    journal_exists=(store.root/'pipeline-v2.sqlite3').is_file()
    if job['counts']['acked'] and receipt is None and not journal_exists:
        raise ValueError('Existing SQLite ACKs have no verified OpenSearch receipts; use a fresh operator state')
    acknowledged_ids = []
    state = Path(__file__).resolve().parents[1]/'.phase2-opensearch'
    context = ssl.create_default_context(cafile=str(state/'opensearch-2.19.8/config/root-ca.pem'))
    opener = build_opener(ProxyHandler({}),HTTPSHandler(context=context),NoRedirect())
    def transport(req, *, timeout, context):
        if req.full_url != reader.url+'/_bulk':
            raise ValueError('unregistered bulk route')
        return opener.open(req,timeout=timeout)
    writer = OpenSearchWriter(reader.url,username='admin',password=(state/'admin.secret').read_text().strip(),
                              ca_file=state/'opensearch-2.19.8/config/root-ca.pem',transport=transport,retries=0,strict_ack=True)
    docs = {}
    for stream,(name,source) in REGISTERED.items():
        for row in ingest_file(ROOT/name,stream=stream,source_id=source,source_kind='SYNTHETIC').records:
            docs[row['record_id']] = row
    eligible={rid:r for rid,r in docs.items() if r['event_time'] is not None}
    expected_ids=sorted(eligible)
    if receipt is not None and receipt!=(reader.url,json.dumps(expected_ids)):
        raise ValueError('Live receipt identity mismatch')
    journal=PipelineJournal(store.root,{'version':'pipeline-v2','job_id':job['job_id'],'run_id':run_id,
                            'snapshot_digest':job['snapshot_digest'],'endpoint':reader.url},eligible)
    stage,acks=journal.check()
    if receipt is not None and not journal_exists:
        for rid in expected_ids:journal.intent(rid);journal.acknowledge(rid)
        _,acks=journal.check()
    with store._connect() as con:
        already={r[0] for r in con.execute('SELECT record_id FROM sink WHERE job_id=?',(job['job_id'],))}
    if any(acks.get(rid)!='ack' for rid in already):
        raise ValueError('SQLite progress lacks durable live ACK identity')
    def acknowledge(row):
        doc = docs[row['record_id']]
        if acks.get(row['record_id'])=='ack':return row['record_id']
        journal.intent(row['record_id'])
        if writer.bulk('n310-'+doc['stream']+'s',[doc]) != 1:
            raise ValueError('bulk not acknowledged')
        journal.acknowledge(row['record_id'])
        acks[row['record_id']]='ack'
        acknowledged_ids.append(row['record_id'])
        return row['record_id']
    if job['state']=='queued':
        job=store.action(job['job_id'],'start')
    if job['state']=='partial_failed':
        job=store.action(job['job_id'],'resume')
    if job['state']=='running':
        journal.stage('replaying')
        job=store.step(job['job_id'],100,acknowledge=acknowledge)
    if job['state']!='completed' or job['counts']!={'input':53,'acked':52,'quarantined':1,'remaining':0}:
        raise ValueError('pipeline not complete')
    journal.stage('awaiting_readback')
    reader.read_fixture()  # Readback after real bulk ACK before persisting ledger.
    expected_ids = sorted(r['record_id'] for r in docs.values() if r['event_time'] is not None)
    if receipt is not None:
        if receipt != (reader.url,json.dumps(expected_ids)):
            raise ValueError('Live receipt identity mismatch')
    elif {rid for rid,status in journal.check()[1].items() if status=='ack'} != set(expected_ids):
        raise ValueError('Incomplete live ACK provenance')
    payload=canonical({'run_id':run_id,'rows':ledger,'counts':counts})
    with sqlite3.connect(store.db) as con:
        con.execute('INSERT OR IGNORE INTO pipeline_receipts VALUES(?,?,?)',(job['job_id'],reader.url,json.dumps(expected_ids)))
        con.execute('CREATE TABLE IF NOT EXISTS pipeline_ledger(run_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        old=con.execute('SELECT payload FROM pipeline_ledger WHERE run_id=?',(run_id,)).fetchone()
        if old and old[0] != payload.decode():
            raise ValueError('immutable ledger mismatch')
        con.execute('INSERT OR IGNORE INTO pipeline_ledger VALUES(?,?)',(run_id,payload.decode()))
    journal.stage('completed')
    return {'run_id':run_id,'job':job,'detector_counts':counts['total'],'storage_backend':'OPENSEARCH',
            'ledger_sha256':hashlib.sha256(payload).hexdigest(),'data_kind':'SYNTHETIC'}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state-root',required=True,type=Path)
    print(json.dumps(run(p.parse_args().state_root),sort_keys=True))
