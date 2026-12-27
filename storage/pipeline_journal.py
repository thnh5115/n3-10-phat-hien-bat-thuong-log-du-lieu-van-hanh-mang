"""Durable local intents/ACKs; external delivery remains at-least-once by ID."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


@contextmanager
def pipeline_lock(root):
    path=Path(root)/'pipeline-v2.lock'
    if path.is_symlink() or path.is_junction(): raise ValueError('linked pipeline lock')
    with path.open('a+b') as handle:
        handle.seek(0,2)
        if not handle.tell(): handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise ValueError('pipeline already running') from None
        try: yield
        finally:
            handle.seek(0)
            if os.name=='nt': msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(handle.fileno(),fcntl.LOCK_UN)


class PipelineJournal:
    def __init__(self, root, binding, documents, *, readonly=False):
        self.path=Path(root)/'pipeline-v2.sqlite3'
        if self.path.is_symlink() or self.path.is_junction(): raise ValueError('linked pipeline journal')
        self.binding,self.documents,self.readonly=binding,documents,readonly
        if readonly:
            self.check()
            return
        with self.connect() as con:
            con.executescript('CREATE TABLE IF NOT EXISTS run(binding TEXT NOT NULL, stage TEXT NOT NULL);'
                             'CREATE TABLE IF NOT EXISTS acks(record_id TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, state TEXT NOT NULL);')
            row=con.execute('SELECT binding FROM run').fetchall()
            if not row:
                if con.execute('SELECT COUNT(*) FROM acks').fetchone()[0]:raise ValueError('ACK journal lost binding')
                con.execute('INSERT INTO run VALUES(?,?)',(encoded(binding),'prepared'))
        self.check()

    def connect(self):
        if self.readonly: return sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5)
        return sqlite3.connect(self.path,timeout=5)

    def check(self):
        with self.connect() as con:
            runs=con.execute('SELECT binding,stage FROM run').fetchall()
            if len(runs)!=1 or runs[0][0]!=encoded(self.binding) or runs[0][1] not in ('prepared','replaying','awaiting_readback','completed'):
                raise ValueError('pipeline journal binding mismatch')
            rows=con.execute('SELECT record_id,payload_sha256,state FROM acks').fetchall()
            for rid,h,state in rows:
                if rid not in self.documents or h!=sha(self.documents[rid]) or state not in ('intent','ack'):
                    raise ValueError('pipeline journal ACK mismatch')
            return runs[0][1],{rid:state for rid,_,state in rows}

    def stage(self, value):
        with self.connect() as con: con.execute('UPDATE run SET stage=?',(value,))

    def intent(self, rid):
        with self.connect() as con:
            con.execute('INSERT OR IGNORE INTO acks VALUES(?,?,?)',(rid,sha(self.documents[rid]),'intent'))

    def acknowledge(self, rid):
        with self.connect() as con:
            changed=con.execute("UPDATE acks SET state='ack' WHERE record_id=? AND payload_sha256=?",(rid,sha(self.documents[rid]))).rowcount
            if changed!=1: raise ValueError('ACK without matching intent')
