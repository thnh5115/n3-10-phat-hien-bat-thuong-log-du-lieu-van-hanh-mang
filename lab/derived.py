"""Versioned reference templates, bounded alert groups, explicit lab-only links."""
import hashlib
import json
import re
from datetime import datetime, timezone


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _hash(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _identity(row, keys):
    values = tuple(row.get(k) for k in keys)
    if not all(isinstance(v, str) and v for v in values):
        return None
    return values


def _time(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo and dt.utcoffset() is not None else None


def _structural(message):
    if not isinstance(message, str) or not message.strip():
        return None
    # Only already-redacted text; deterministic structural replacement, not a learned miner.
    return re.sub(r"\b\d+\b", "<num>", message.strip().lower())


def fit_templates(records, version="template-lab-v1"):
    """Explicit train/reference fit; no implicit fit on validation/test/holdout."""
    if not isinstance(version, str) or not version or len(version) > 64:
        raise ValueError("invalid-state-version")
    entries = set()
    for row in records:
        if row.get("split") not in ("train", "reference"):
            raise ValueError("reference-only-fit")
        boundary = _identity(row, ("source_id", "source_revision", "entity_id"))
        template = _structural(row.get("message_redacted"))
        if boundary and template:
            entries.add((*boundary, template))
    templates = [{"source_id": s, "source_revision": r, "entity_id": e,
                  "pattern": p, "template_id": "tpl-" + _hash([version, s, r, e, p])[:24]}
                 for s, r, e, p in sorted(entries)]
    state = {"version": version, "fit_scope": "TRAIN_REFERENCE_ONLY", "templates": templates}
    state["state_hash"] = _hash(state)
    return state


def assign_templates(records, state):
    """Never mutate state; unknown records are not inserted into fit inventory."""
    if not isinstance(state, dict) or state.get("fit_scope") != "TRAIN_REFERENCE_ONLY" or state.get("state_hash") != _hash({k: v for k, v in state.items() if k != "state_hash"}):
        raise ValueError("invalid-template-state")
    lookup = {(t["source_id"], t["source_revision"], t["entity_id"], t["pattern"]): t["template_id"] for t in state["templates"]}
    result = []
    for row in records:
        boundary = _identity(row, ("source_id", "source_revision", "entity_id"))
        pattern = _structural(row.get("message_redacted"))
        template_id = lookup.get((*boundary, pattern)) if boundary and pattern else None
        result.append({"record_id": row.get("record_id"), "template_id": template_id,
                       "assignment_status": "known" if template_id else "unknown",
                       "state_version": state["version"]})
    return result


def group_detections(detections, policy):
    """Half-open [start,start+duration), independent groups with original IDs."""
    version = policy.get("policy_version")
    duration = policy.get("max_duration_seconds")
    if not isinstance(version, str) or not version or type(duration) not in (int, float) or not 0 < duration <= 86400:
        raise ValueError("invalid-group-policy")
    keys = ("source_id", "source_revision", "run_id", "entity_id", "stream", "method", "recipe_version")
    buckets = {}
    ungrouped = []
    ids = set()
    for row in detections:
        rid = row.get("detection_id")
        if not isinstance(rid, str) or not rid or rid in ids:
            raise ValueError("invalid-or-duplicate-detection-id")
        ids.add(rid)
        key, time = _identity(row, keys), _time(row.get("event_time"))
        if key is None or time is None:
            ungrouped.append({"detection_id": rid, "reason": "missing-identity" if key is None else "unknown-timezone"})
        else:
            buckets.setdefault(key, []).append((time, rid))
    groups = []
    for key, items in sorted(buckets.items()):
        start, members = None, []
        for time, rid in sorted(items):
            if start is None or (time - start).total_seconds() >= duration:
                if members:
                    groups.append(_group(key, start, members, version))
                start, members = time, []
            members.append(rid)
        if members:
            groups.append(_group(key, start, members, version))
    return {"groups": sorted(groups, key=lambda g: g["group_id"]),
            "ungrouped": sorted(ungrouped, key=lambda r: r["detection_id"])}


def _group(key, start, members, version):
    return {"group_id": "grp-" + _hash([version, key, start.isoformat(), members])[:24],
            "member_detection_ids": members, "policy_version": version}


def correlate(logs, metrics, mapping, *, trusted_mapping_digests):
    """Relate synthetic records only with a caller-registered mapping digest.

    The mapping's own digest checks content integrity, not identity or a signature.
    The caller must supply an independently approved digest allowlist; never
    derive that trust anchor from the mapping, public manifest, or these rows.
    """
    empty = {"related": [], "reason": "mapping-unavailable"}
    if not isinstance(mapping, dict):
        return empty
    core = {k: v for k, v in mapping.items() if k != "digest"}
    try:
        approved = (isinstance(trusted_mapping_digests, (set, frozenset))
                    and all(isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d)
                            for d in trusted_mapping_digests))
        valid = (mapping["provenance"] == "PUBLIC_SYNTHETIC"
                 and (mapping["map_version"], mapping["generator_version"])
                 == ("lab-map-v1", "schedule-lab-v1")
                 and isinstance(mapping["lab_run_id"], str) and bool(mapping["lab_run_id"])
                 and approved and mapping["digest"] in trusted_mapping_digests
                 and mapping["digest"] == _hash(core)
                 and set(mapping["sources"]) == {"log", "metric"}
                 and all(_identity(mapping["sources"][s], ("source_id", "source_revision")) for s in ("log", "metric"))
                 and isinstance(mapping["entity_map"], dict) and bool(mapping["entity_map"]))
    except (KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        return {"related": [], "reason": "invalid-mapping"}
    def eligible(row, stream):
        return (row.get("stream") == stream and row.get("run_id") == mapping["lab_run_id"]
                and _identity(row, ("source_id", "source_revision")) == _identity(mapping["sources"][stream], ("source_id", "source_revision"))
                and row.get("provenance") == "PUBLIC_SYNTHETIC"
                and isinstance(row.get("record_id"), str) and bool(row["record_id"])
                and isinstance(row.get("entity_id"), str) and bool(row["entity_id"]))
    related = []
    for log in logs:
        if not eligible(log, "log"):
            continue
        start, end = _time(log.get("start_time")), _time(log.get("end_time"))
        if start is None or end is None or start >= end:
            continue
        for metric in metrics:
            if not eligible(metric, "metric") or mapping["entity_map"].get(log["entity_id"]) != metric["entity_id"]:
                continue
            left, right = _time(metric.get("start_time")), _time(metric.get("end_time"))
            if left is not None and right is not None and left < right and max(start, left) < min(end, right):
                related.append({"log_ref": log["record_id"], "metric_ref": metric["record_id"],
                                "relation": "same-lab-entity-time-overlap", "map_version": mapping["map_version"]})
    return {"related": sorted(related, key=lambda r: (r["log_ref"], r["metric_ref"])),
            "reason": None if related else "no-verified-overlap"}