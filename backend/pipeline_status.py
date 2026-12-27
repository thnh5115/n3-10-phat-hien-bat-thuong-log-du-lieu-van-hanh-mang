"""Fixed operator-selected, read-only live receipt view with fresh snapshot checks."""
import json
from poc.backend.schedule import ReplayStore,ReplaySpec
from poc.ingestion.pipeline import ingest_file
from poc.ingestion.w08_fixture import ROOT,REGISTERED
from poc.storage.pipeline_journal import PipelineJournal
from poc.ml.w08_point_rule import score,load_config,canonical
from poc.backend.w08_point_rule import load_run


def read_status(root,reader):
    if root is None or reader is None:raise ValueError('Live pipeline monitor not configured')
    snapshot=reader.read_fixture()
    store=ReplayStore(root,readonly=True)
    with store._connect() as con:
        row=con.execute("SELECT job_id FROM jobs WHERE idem='pipeline-v1'").fetchone()
        if row is None:raise ValueError('No live pipeline')
    job=store.verify_snapshot(row[0],ReplaySpec('w08-synthetic-v1','pipeline-v1',1000.0))
    run=load_run('registered')['run_id']
    docs={}
    for stream,(name,source) in REGISTERED.items():
        for r in ingest_file(ROOT/name,stream=stream,source_id=source,source_kind='SYNTHETIC').records:
            if r['event_time'] is not None:docs[r['record_id']]=r
    binding={'version':'pipeline-v2','job_id':job['job_id'],'run_id':run,'snapshot_digest':job['snapshot_digest'],'endpoint':'https://127.0.0.1:9200'}
    stage,acks=PipelineJournal(store.root,binding,docs,readonly=True).check()
    with store._connect() as con:
        receipt=con.execute('SELECT endpoint,record_ids FROM pipeline_receipts WHERE job_id=?',(job['job_id'],)).fetchone()
        ledger=(con.execute('SELECT payload FROM pipeline_ledger WHERE run_id=?',(run,)).fetchone()
                if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pipeline_ledger'").fetchone() else None)
    rows,_,counts=score(snapshot,load_config(False),run)
    expected=canonical({'run_id':run,'rows':rows,'counts':counts}).decode()
    complete=(stage=='completed' and job['state']=='completed' and len(acks)==52 and all(v=='ack' for v in acks.values())
              and receipt is not None and tuple(receipt)==(binding['endpoint'],json.dumps(sorted(docs)))
              and ledger is not None and ledger[0]==expected)
    if stage=='completed' and not complete:raise ValueError('Live receipt reconciliation failed')
    return {'run_id':run,'job':job,'stage':stage,'storage_backend':'OPENSEARCH','complete':complete,
            'durable_acks':sum(v=='ack' for v in acks.values()),'readback_verified':True,'detector_counts':counts['total']}
