"""Deterministic file-only PUBLIC_SYNTHETIC lab CLI; no faults, network or labels."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .derived import _bytes, _hash, correlate


def generate(seed, count=4, variant="base"):
    """Pure generator; variant shares parent partition, never changes train/test split."""
    if type(seed) is not int or not 0 <= seed <= 2**32 - 1 or type(count) is not int or not 1 <= count <= 100 or not isinstance(variant, str) or not variant.isascii() or not 1 <= len(variant) <= 32 or not variant.replace("-", "").replace("_", "").isalnum():
        raise ValueError("invalid-lab-parameters")
    parent = _hash(["schedule-lab-v1", seed])[:24]
    run = _hash([parent, variant])[:24]
    log_source = {"source_id": "src-" + _hash([parent, "logs"])[:20], "source_revision": "lab-log-v1"}
    metric_source = {"source_id": "src-" + _hash([parent, "metrics"])[:20], "source_revision": "lab-metric-v1"}
    entity_log, entity_metric = "ent-" + _hash([parent, "log-entity"])[:20], "ent-" + _hash([parent, "metric-entity"])[:20]
    mapping = {"map_version": "lab-map-v1", "generator_version": "schedule-lab-v1", "lab_run_id": run, "provenance": "PUBLIC_SYNTHETIC",
               "sources": {"log": log_source, "metric": metric_source}, "entity_map": {entity_log: entity_metric}}
    mapping["digest"] = _hash(mapping)
    logs, metrics = [], []
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index in range(count):
        t = start + timedelta(minutes=index * 2)
        begin, end = t.isoformat(), (t + timedelta(minutes=1)).isoformat()
        common = {"run_id": run, "provenance": "PUBLIC_SYNTHETIC", "start_time": begin, "end_time": end}
        logs.append(dict(common, **log_source, stream="log", entity_id=entity_log,
                         record_id="rec-" + _hash([run, index, "log"])[:24],
                         message_redacted="service heartbeat observed"))
        metrics.append(dict(common, **metric_source, stream="metric", entity_id=entity_metric,
                            record_id="rec-" + _hash([run, index, "metric"])[:24],
                            metric_name="requests_per_second", unit="requests_per_second", value=10 + (seed + index) % 7))
    manifest = {"generator_version": "schedule-lab-v1", "provenance": "PUBLIC_SYNTHETIC",
                "normalizer_source_kind_alias": "SYNTHETIC", "seed": seed, "partition_id": parent,
                "run_id": run, "variant": variant, "count": count,
                "sources": mapping["sources"], "entity_map_digest": _hash(mapping["entity_map"]),
                "time_basis": "aware UTC half-open intervals", "mapping_digest": mapping["digest"],
                "logs_digest": _hash(logs), "metrics_digest": _hash(metrics)}
    return {"logs": logs, "metrics": metrics, "mapping": mapping, "manifest": manifest}


def _safe_owned_path(path):
    """Reject lexical traversal and escapes through existing physical ancestors."""
    root = Path(__file__).resolve().parents[1]
    raw = Path(path)
    if ".." in raw.parts:
        raise ValueError("parent-traversal-not-allowed")
    candidate = raw.absolute()
    if not candidate.is_relative_to(root) or candidate == root:
        raise ValueError("output-outside-owned-worktree")
    for item in (candidate, *candidate.parents):
        # Windows junctions/reparse directories are not necessarily symlinks.
        if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
            raise ValueError("link-not-allowed")
        if item == root:
            break
    # strict=False resolves the deepest existing ancestor even for a new leaf.
    if not candidate.resolve(strict=False).is_relative_to(root):
        raise ValueError("output-outside-owned-worktree")
    return candidate

def _safe_directory(path, *, must_exist=False):
    candidate = _safe_owned_path(path)
    if must_exist and not candidate.is_dir():
        raise ValueError("missing-input-directory")
    return candidate


def _payload(data):
    return {"public/logs.jsonl": b"".join(_bytes(r) + b"\n" for r in data["logs"]),
            "public/metrics.jsonl": b"".join(_bytes(r) + b"\n" for r in data["metrics"]),
            "public/mapping.json": _bytes(data["mapping"]) + b"\n",
            "public/manifest.json": _bytes(data["manifest"]) + b"\n",
            # Operator-only expected relation refs; never serialized into public payload.
            "operator/expected.json": _bytes({"expected_pairs": sorted([[log["record_id"], metric["record_id"]] for log, metric in zip(data["logs"], data["metrics"]) ]), "run_id": data["manifest"]["run_id"]}) + b"\n"}


def _write(output, data):
    target = _safe_directory(output)
    files = _payload(data)
    if target.exists():
        for name in ("public", "operator", *files):
            _safe_owned_path(target / name)
        if not target.is_dir() or sorted(str(p.relative_to(target)).replace("\\", "/") for p in target.rglob("*")) != sorted(["operator", "public", *files]):
            raise ValueError("existing-output-collision")
        if any((target / name).is_symlink() or (target / name).read_bytes() != contents for name, contents in files.items()):
            raise ValueError("existing-output-collision")
        return
    if not target.parent.is_dir():
        raise ValueError("parent-directory-missing")
    target.mkdir()
    (target / "public").mkdir()
    (target / "operator").mkdir()
    for name, contents in files.items():
        _safe_owned_path(target / name)
        with (target / name).open("xb") as handle:
            handle.write(contents)


def _read_json(path):
    _safe_owned_path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("unsafe-input")
    return json.loads(path.read_text(encoding="utf-8"))


def _read_rows(path):
    _safe_owned_path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("unsafe-input")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("generate")
    create.add_argument("--seed", type=int, required=True)
    create.add_argument("--count", type=int, default=4)
    create.add_argument("--variant", default="base")
    create.add_argument("--output", required=True)
    links = sub.add_parser("correlate")
    links.add_argument("--input", required=True)
    links.add_argument("--trusted-mapping-digest", required=True,
                       help="operator-approved mapping SHA-256 from a separate registry, not public manifest")
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            data = generate(args.seed, count=args.count, variant=args.variant)
            _write(args.output, data)
            print(json.dumps({"run_id": data["manifest"]["run_id"], "output_status": "exact-bytes-existing-or-created"}))
        else:
            root = _safe_directory(args.input, must_exist=True)
            public = root / "public"
            _safe_directory(public, must_exist=True)
            if not public.is_dir():
                raise ValueError("unsafe-public-directory")
            manifest = _read_json(public / "manifest.json")
            logs, metrics, mapping = _read_rows(public / "logs.jsonl"), _read_rows(public / "metrics.jsonl"), _read_json(public / "mapping.json")
            if manifest.get("logs_digest") != _hash(logs) or manifest.get("metrics_digest") != _hash(metrics) or manifest.get("mapping_digest") != mapping.get("digest") or manifest.get("run_id") != mapping.get("lab_run_id"):
                raise ValueError("invalid-public-manifest")
            print(json.dumps(correlate(logs, metrics, mapping,
                                       trusted_mapping_digests={args.trusted_mapping_digest}), sort_keys=True))
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.exit(2, "lab operation rejected: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
