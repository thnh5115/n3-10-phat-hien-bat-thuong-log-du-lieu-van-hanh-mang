"""Approved local point-rule acceptance B v1, exercising fresh CLI output."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from poc.ingestion.pipeline import ingest_file


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("controls", [False, True], ids=["registered53", "controls11"])
def test_scope_b_v1(tmp_path, controls):
    folder = "w08_point_controls" if controls else "w08"
    config = "w08-point-rule-controls-config.json" if controls else "w08-point-rule-config.json"
    files = [
        "poc/__init__.py", "poc/ml/__init__.py", "poc/ml/w08_point_rule.py",
        "poc/ingestion/__init__.py", "poc/ingestion/pipeline.py", "poc/ingestion/w08_fixture.py",
        f"poc/contracts/{config}", "poc/contracts/w08-point-rule-schema.json",
        *(f"poc/fixtures/{folder}/{s}s.jsonl" for s in ("log", "metric")),
    ]
    for name in files:
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)

    command = [sys.executable, "-E", "-B", "-m", "poc.ml.w08_point_rule"]
    if controls:
        command.append("--positive-controls")
    output = subprocess.check_output(command, cwd=tmp_path, text=True)
    run = Path(output.strip()).resolve()
    assert run.is_relative_to(tmp_path.resolve())
    manifest, ledger, public = [json.loads((run / name).read_bytes()) for name in
                                ("manifest.json", "status_ledger.json", "public_projection.json")]
    assert run.name == manifest["run_id"] == ledger["run_id"] == public["run_id"]
    assert public["rule_version"] == manifest["rule_version"] == "w08-point-rule-v0.1"
    expected = {}
    positives = set()
    for stream, count in zip(("log", "metric"), (6, 5) if controls else (26, 27)):
        path = tmp_path / f"poc/fixtures/{folder}/{stream}s.jsonl"
        source = ("w08-control-" if controls else "w08-") + stream
        assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest["input_identity"][stream]["sha256"]
        batch = ingest_file(path, stream=stream, source_id=source, source_kind="SYNTHETIC",
                            max_bytes=100000, max_rows=100)
        assert len(batch.records) == count
        for line, record in enumerate(batch.records, 1):
            rid = record["record_id"]
            assert rid not in expected
            # Expected fixture line numbers specified independently of detector output.
            positive = controls and line in ({"log": {3, 4}, "metric": {2, 3, 5}}[stream])
            missing = stream == "metric" and line == 4
            unknown = controls and stream == "log" and line in (5, 6)
            reason = "missing-value" if missing else "unknown-severity" if unknown else None
            expected[rid] = (stream, source, "w08-" + rid, reason, positive)
            if positive:
                positives.add(rid)

    rows = ledger["rows"]
    assert len(rows) == len(expected) == (11 if controls else 53)
    assert {r["record_id"] for r in rows} == expected.keys()
    for r in rows:
        stream, source, ref, reason, positive = expected[r["record_id"]]
        assert (r["stream"], r["source_id"], r["evidence_ref"]) == (stream, source, ref)
        assert r["status"] == ("not_scoreable" if reason else "scored")
        assert r["reason"] == reason
        assert r["flagged"] is (None if reason else positive)
    assert manifest["counts"]["total"] == dict(input=len(rows), scored=8 if controls else 52,
                                                not_scoreable=3 if controls else 1, flagged=len(positives))
    alerts = public["items"]
    assert len(alerts) == len(positives) == (5 if controls else 0)
    assert {a["record_id"] for a in alerts} == positives
    for alert in alerts:
        stream, source, ref, _, _ = expected[alert["record_id"]]
        assert (alert["stream"], alert["source_id"], alert["evidence_refs"]) == (stream, source, [ref])
