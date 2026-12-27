"""Local synthetic schedule lab; no private holdout or frozen-model imports."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from poc.lab import assign_templates, correlate, fit_templates, generate, group_detections


ROOT = Path(__file__).resolve().parents[1]


def test_fit_reference_only_unknown_assignment_immutable_and_boundary():
    records = [
        {"record_id": "a", "source_id": "lab", "source_revision": "r1", "entity_id": "x", "message_redacted": "error disk 12"},
        {"record_id": "b", "source_id": "lab", "source_revision": "r1", "entity_id": "x", "message_redacted": "error disk 13"},
    ]
    # Scope is an operator-side view, not a predictor field in public records.
    reference = [dict(row, split="reference") for row in records]
    state = fit_templates(reference, version="template-lab-v1")
    frozen = json.dumps(state, sort_keys=True)
    assigned = assign_templates(records + [dict(records[0], record_id="c", message_redacted="unseen event"), dict(records[0], record_id="d", entity_id="y")], state)
    assert assigned[0]["template_id"] == assigned[1]["template_id"]
    assert [a["assignment_status"] for a in assigned] == ["known", "known", "unknown", "unknown"]
    assert json.dumps(state, sort_keys=True) == frozen
    assert state == fit_templates(list(reversed(reference)), version="template-lab-v1")
    with pytest.raises(ValueError):
        fit_templates([dict(records[0], record_id="x", split="test")])


def test_group_bounded_no_chaining_and_no_dropped_detection():
    def d(i, minute, **kw):
        return dict(detection_id=i, source_id="s", source_revision="r", run_id="run", entity_id="e", stream="log", method="rule", recipe_version="v1", event_time=f"2026-01-01T00:{minute:02d}:00Z", **kw)
    rows = [d("c", 8), d("a", 0), d("b", 4), dict(d("d", 9), entity_id="other")]
    groups = group_detections(rows, {"policy_version": "group-lab-v1", "max_duration_seconds": 300})
    assert sorted(i for g in groups["groups"] for i in g["member_detection_ids"]) == ["a", "b", "c", "d"]
    assert sorted(len(g["member_detection_ids"]) for g in groups["groups"]) == [1, 1, 2]
    assert groups == group_detections(list(reversed(rows)), {"policy_version": "group-lab-v1", "max_duration_seconds": 300})
    assert group_detections([dict(rows[0], event_time="2026-01-01T00:00:00")], {"policy_version": "v", "max_duration_seconds": 300})["ungrouped"][0]["reason"] == "unknown-timezone"


def test_correlation_requires_explicit_lab_mapping_and_half_open_overlap():
    data = generate(17, count=2)
    logs, metrics, mapping = data["logs"], data["metrics"], data["mapping"]
    trusted = {mapping["digest"]}  # caller-owned registration, never inferred by correlate
    result = correlate(logs, metrics, mapping, trusted_mapping_digests=trusted)
    assert len(result["related"]) == 2
    assert set(result["related"][0]) == {"log_ref", "metric_ref", "relation", "map_version"}
    assert correlate(logs, metrics, None, trusted_mapping_digests=trusted) == {"related": [], "reason": "mapping-unavailable"}
    assert not correlate(logs, [dict(metrics[0], run_id="foreign")], mapping, trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, [dict(metrics[0], source_id="nab_speed_7578")], mapping, trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, [dict(metrics[0], entity_id="foreign")], mapping, trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, [dict(metrics[0], start_time=logs[0]["end_time"], end_time=logs[1]["start_time"])], mapping, trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, [dict(metrics[0], start_time="2026-01-01T00:00:00")], mapping, trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, metrics, dict(mapping, digest="bad"), trusted_mapping_digests=trusted)["related"]
    assert not correlate(logs, metrics, dict(mapping, provenance="PUBLIC_REAL"), trusted_mapping_digests=trusted)["related"]


def test_generator_determinism_opaque_split_and_separated_public():
    a = generate(99, count=3, variant="one")
    b = generate(99, count=3, variant="two")
    assert a == generate(99, count=3, variant="one")
    assert a["manifest"]["partition_id"] == b["manifest"]["partition_id"]
    assert a["manifest"]["run_id"] != b["manifest"]["run_id"]
    assert a["manifest"]["provenance"] == "PUBLIC_SYNTHETIC"
    assert a["mapping"]["digest"]
    assert all("truth" not in json.dumps(x).lower() and "label" not in json.dumps(x).lower() for x in (a["logs"], a["metrics"], a["mapping"], a["manifest"]))


def test_group_identity_boundaries_and_missing_entity_are_explicit():
    base = dict(source_id="s", source_revision="r", run_id="run", entity_id="e", stream="log", method="rule", recipe_version="v1", event_time="2026-01-01T00:00:00Z")
    rows = [dict(base, detection_id="a"), dict(base, detection_id="b", run_id="foreign"),
            dict(base, detection_id="c", method="if"), dict(base, detection_id="d", source_revision="r2"),
            dict(base, detection_id="e", entity_id=None)]
    original = json.dumps(rows)
    result = group_detections(rows, {"policy_version": "lab-v1", "max_duration_seconds": 300})
    assert len(result["groups"]) == 4
    assert result["ungrouped"] == [{"detection_id": "e", "reason": "missing-identity"}]
    assert json.dumps(rows) == original


def test_assignment_rejects_corrupt_state_and_fit_rejects_holdout():
    record = dict(record_id="a", source_id="s", source_revision="r", entity_id="e", message_redacted="event 1")
    state = fit_templates([dict(record, split="train")])
    with pytest.raises(ValueError, match="invalid-template-state"):
        assign_templates([record], dict(state, templates=[]))
    with pytest.raises(ValueError, match="reference-only-fit"):
        fit_templates([dict(record, split="holdout")])

@pytest.mark.parametrize("split", [None, "validation", "test", "holdout", "unknown", "TRAIN"])
def test_fit_rejects_missing_or_nonreference_scope(split):
    record = dict(source_id="s", source_revision="r", entity_id="e", message_redacted="event 1")
    if split is not None:
        record["split"] = split
    with pytest.raises(ValueError, match="reference-only-fit"):
        fit_templates([record])
    if split is None:
        with pytest.raises(ValueError, match="reference-only-fit"):
            fit_templates([dict(record, split=None)])

def test_mapping_requires_caller_registration_and_supported_versions():
    from poc.lab.derived import _hash
    data = generate(17, count=1)
    mapping = data["mapping"]
    args = (data["logs"], data["metrics"])
    assert correlate(*args, mapping, trusted_mapping_digests=set())["related"] == []
    assert correlate(*args, mapping, trusted_mapping_digests={"0" * 64})["related"] == []
    for change in ({"map_version": "arbitrary-v2"}, {"generator_version": "unknown-generator"}):
        foreign = {**mapping, **change}
        foreign["digest"] = _hash({k: v for k, v in foreign.items() if k != "digest"})
        assert not correlate(*args, foreign, trusted_mapping_digests={foreign["digest"]})["related"]
    assert not correlate(*args, mapping, trusted_mapping_digests={mapping["digest"] * 2})["related"]
    public_real_logs = [dict(data["logs"][0], source_id="bgl-log", provenance="PUBLIC_REAL")]
    public_real_metrics = [dict(data["metrics"][0], source_id="nab-metric", provenance="PUBLIC_REAL")]
    assert not correlate(public_real_logs, public_real_metrics, mapping,
                         trusted_mapping_digests={mapping["digest"]})["related"]
    assert all("split" not in row and "label" not in row for row in data["logs"] + data["metrics"])

def test_path_rejects_parent_traversal_before_touching_outside_file(tmp_path):
    from poc.lab.cli import _safe_directory, _write
    outside = tmp_path / "protected.txt"
    outside.write_text("untouched", encoding="utf-8")
    traversal = ROOT / "lab" / os.path.relpath(outside, ROOT / "lab")
    assert ".." in traversal.parts
    with pytest.raises(ValueError):
        _write(traversal, generate(9))
    with pytest.raises(ValueError):
        _safe_directory(traversal, must_exist=True)
    assert outside.read_text(encoding="utf-8") == "untouched"

def test_path_rejects_unknown_child_of_symlink_or_junction(tmp_path):
    from poc.lab.cli import _safe_directory, _write
    outside = tmp_path / "protected.txt"
    outside.write_text("untouched", encoding="utf-8")
    link = ROOT / "lab" / ("_test_link_" + uuid.uuid4().hex)
    try:
        try:
            link.symlink_to(tmp_path, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("directory symlink unavailable on this host")
        unknown = link / "not-yet-created" / "target"
        with pytest.raises(ValueError):
            _safe_directory(unknown, must_exist=True)
        with pytest.raises(ValueError):
            _write(unknown, generate(9))
        assert outside.read_text(encoding="utf-8") == "untouched"
        assert not (tmp_path / "not-yet-created").exists()
    finally:
        if link.is_symlink():
            link.unlink()

@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction only")
def test_path_rejects_unknown_child_of_junction(tmp_path):
    from poc.lab.cli import _safe_directory
    link = ROOT / "lab" / ("_test_junction_" + uuid.uuid4().hex)
    try:
        created = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path)],
                                 capture_output=True)
        if created.returncode != 0:
            pytest.skip("junction creation unavailable on this host")
        with pytest.raises(ValueError):
            _safe_directory(link / "unknown" / "child")
    finally:
        if link.is_junction():
            link.rmdir()  # remove the junction entry, never its target


def test_cli_file_only_idempotence_collision_and_operator_separation(tmp_path):
    # Use a fresh owned path inside this worktree; no external paths or network.
    out = ROOT / "lab" / ("_test_" + uuid.uuid4().hex)
    base = [sys.executable, "-B", "-m", "poc.lab.cli", "generate", "--seed", "9", "--count", "2", "--output", str(out)]
    try:
        first = subprocess.run(base, cwd=ROOT.parent, capture_output=True, text=True)
        assert first.returncode == 0, first.stderr
        assert subprocess.run(base, cwd=ROOT.parent, capture_output=True).returncode == 0
        assert (out / "public" / "logs.jsonl").exists()
        assert (out / "operator" / "expected.json").exists()
        assert not (out / "public" / "expected.json").exists()
        changed = [sys.executable, "-B", "-m", "poc.lab.cli", "generate", "--seed", "9", "--count", "3", "--output", str(out)]
        assert subprocess.run(changed, cwd=ROOT.parent, capture_output=True).returncode != 0
        wrong = subprocess.run(base[:-1] + [str(tmp_path / "escape")], cwd=ROOT.parent, capture_output=True)
        assert wrong.returncode != 0
        trusted_digest = generate(9, count=2)["mapping"]["digest"]
        correlate_cmd = [sys.executable, "-B", "-m", "poc.lab.cli", "correlate", "--input", str(out), "--trusted-mapping-digest", trusted_digest]
        related = subprocess.run(correlate_cmd, cwd=ROOT.parent, capture_output=True, text=True)
        assert related.returncode == 0, related.stderr
        pairs = sorted([[r["log_ref"], r["metric_ref"]] for r in json.loads(related.stdout)["related"]])
        assert pairs == json.loads((out / "operator" / "expected.json").read_text())["expected_pairs"]
        assert len(pairs) == 2
        mapping_file = out / "public" / "mapping.json"
        mapping_file.write_text('{"tampered":true}', encoding="utf-8")
        denied = subprocess.run(correlate_cmd, cwd=ROOT.parent, capture_output=True)
        assert denied.returncode != 0
        outside = tmp_path / "outside.json"
        outside.write_text("untouched", encoding="utf-8")
        traversal = ROOT / "lab" / os.path.relpath(outside, ROOT / "lab")
        rejected = subprocess.run(base[:-1] + [str(traversal)], cwd=ROOT.parent, capture_output=True)
        assert rejected.returncode != 0
        assert outside.read_text(encoding="utf-8") == "untouched"
        assert subprocess.run(correlate_cmd[:-3] + [str(traversal), "--trusted-mapping-digest", trusted_digest], cwd=ROOT.parent, capture_output=True).returncode != 0
    finally:
        import shutil
        shutil.rmtree(out, ignore_errors=True)