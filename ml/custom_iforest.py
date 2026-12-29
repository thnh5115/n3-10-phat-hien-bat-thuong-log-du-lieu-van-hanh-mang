"""Deterministic pure-Python Isolation Forest & Median/MAD for custom intake exploration.

Zero external dependencies beyond Python stdlib so it runs natively inside the
26-wheel hashlocked serving environment. Strictly separate from frozen Phase 2 / W08
models and private evaluation: IF uses strict '>', Rule uses '>=' (or 'in' for log
severity), hybrid components are reported separately, and canonical_complete=False.
"""
from collections import Counter
import math
import random
import re

from poc.storage.custom_intake import evaluate_preview_rule

MODEL_ID = 'n310-custom-exploratory-iforest-v1'
SEED = 17
N_ESTIMATORS = 64
MAX_SAMPLES = 128
EULER_GAMMA = 0.5772156649015329

_TOKEN_CLEAN_RE = re.compile(
    r'\b(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F]{8,}|0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b'
)
_ERROR_HINT_RE = re.compile(
    r'\b(?:exception|error|fail(?:ed|ure)?|broken|refused|timeout|time\s+out|'
    r'closed|shutdown|denied|cannot|interrupt(?:ed)?|fatal|panic|unreachable)\b',
    re.IGNORECASE,
)


def _c_factor(n: int) -> float:
    if n <= 1:
        return 0.0
    if n == 2:
        return 1.0
    return 2.0 * (math.log(n - 1.0) + EULER_GAMMA) - 2.0 * (n - 1.0) / n


def _build_itree(points: list[list[float]], rng: random.Random, depth: int, max_depth: int) -> tuple:
    n = len(points)
    if depth >= max_depth or n <= 1:
        return ('leaf', n)
    dim = len(points[0])
    candidates = []
    for d in range(dim):
        lo = min(p[d] for p in points)
        hi = max(p[d] for p in points)
        if hi > lo:
            candidates.append((d, lo, hi))
    if not candidates:
        return ('leaf', n)
    feat, lo, hi = rng.choice(candidates)
    split = lo + rng.random() * (hi - lo)
    left = [p for p in points if p[feat] < split]
    right = [p for p in points if p[feat] >= split]
    if not left or not right:
        return ('leaf', n)
    return (
        'node',
        feat,
        split,
        _build_itree(left, rng, depth + 1, max_depth),
        _build_itree(right, rng, depth + 1, max_depth),
    )


def _path_length(point: list[float], tree: tuple, depth: int = 0) -> float:
    node = tree
    d = depth
    while node[0] == 'node':
        _, feat, split, left, right = node
        node = left if point[feat] < split else right
        d += 1
    return d + _c_factor(node[1])


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 1.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    weight = pos - lo
    return ordered[lo] * (1.0 - weight) + ordered[hi] * weight


def _median(values: list[float]) -> float:
    return _quantile(values, 0.5)


def _log_template_key(message: str) -> str:
    masked = _TOKEN_CLEAN_RE.sub('<*>', message or '')
    return ' '.join(masked.split())[:240]


def _extract_features(stream: str, records: list[dict]) -> tuple[list[int], list[list[float]], list[float], list[str]]:
    """Return (scoreable_indices, feature_matrix, mad_scalar_series, feature_names)."""
    if stream == 'metric':
        idxs, matrix, scalars = [], [], []
        for i, rec in enumerate(records):
            val = rec.get('value')
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                fv = float(val)
                idxs.append(i)
                matrix.append([fv])
                scalars.append(fv)
        return idxs, matrix, scalars, ['value']

    templates = [_log_template_key(r.get('message_redacted') or '') for r in records]
    services = [str(r.get('service') or 'unknown') for r in records]
    tpl_counts = Counter(templates)
    svc_counts = Counter(services)
    n_total = max(1, len(records))

    raw_matrix = []
    scalars = []
    idxs = []
    for i, rec in enumerate(records):
        msg = rec.get('message_redacted') or ''
        tpl_rarity = math.log((n_total + 1.0) / (tpl_counts[templates[i]] + 1.0))
        svc_rarity = math.log((n_total + 1.0) / (svc_counts[services[i]] + 1.0))
        msg_len = math.log1p(len(msg))
        err_hits = float(len(_ERROR_HINT_RE.findall(msg)))
        non_alpha = sum(1 for ch in msg if not ch.isalpha() and not ch.isspace())
        punct_ratio = non_alpha / max(1, len(msg))
        idxs.append(i)
        raw_matrix.append([tpl_rarity, svc_rarity, msg_len, err_hits, punct_ratio])
        scalars.append(tpl_rarity)

    # Robust per-feature scaling so no single feature dominates random splits
    if raw_matrix:
        dim = len(raw_matrix[0])
        meds = [_median([row[d] for row in raw_matrix]) for d in range(dim)]
        scales = []
        for d in range(dim):
            mad = _median([abs(row[d] - meds[d]) for row in raw_matrix])
            scales.append(mad if mad > 0 else 1.0)
        matrix = [[(row[d] - meds[d]) / scales[d] for d in range(dim)] for row in raw_matrix]
    else:
        matrix = []
    return idxs, matrix, scalars, [
        'template_rarity', 'service_rarity', 'message_len_log', 'error_keyword_hits', 'symbol_ratio',
    ]


def analyze_custom_records(
    stream: str,
    records: list[dict],
    *,
    quantile: float = 0.95,
    metric_threshold: float = 100.0,
) -> dict:
    """Run deterministic IF ('>') + Median/MAD ('>') + Rule ('>=' / 'in') on custom records."""
    if stream not in ('log', 'metric'):
        raise ValueError('stream must be log or metric')
    if not math.isfinite(quantile) or not 0.50 <= quantile <= 0.999:
        raise ValueError('quantile must be between 0.50 and 0.999')
    if not math.isfinite(metric_threshold):
        raise ValueError('metric_threshold must be finite')

    idxs, matrix, scalars, feature_names = _extract_features(stream, records)
    n_scoreable = len(idxs)

    if n_scoreable < 4:
        raise ValueError('Cần tối thiểu 4 bản ghi có giá trị hợp lệ để chạy Isolation Forest')

    rng = random.Random(SEED)
    psi = min(MAX_SAMPLES, n_scoreable)
    max_depth = max(1, int(math.ceil(math.log2(max(2, psi)))))
    norm = _c_factor(psi) or 1.0

    trees = []
    for _ in range(N_ESTIMATORS):
        sample = rng.sample(matrix, psi) if n_scoreable > psi else list(matrix)
        trees.append(_build_itree(sample, rng, 0, max_depth))

    if_scores = []
    for vec in matrix:
        avg_len = sum(_path_length(vec, t) for t in trees) / N_ESTIMATORS
        score = round(2.0 ** (-avg_len / norm), 6)
        if_scores.append(score)

    med = _median(scalars)
    mad = _median([abs(v - med) for v in scalars])
    scale = mad if mad > 0 else 1.0
    mad_policy = 'unit_scale' if mad == 0 else 'mad'
    mad_scores = [round(abs(v - med) / scale, 6) for v in scalars]

    if_threshold = round(_quantile(if_scores, quantile), 6)
    mad_threshold = round(_quantile(mad_scores, quantile), 6)

    score_by_idx = {
        rec_idx: (if_s, mad_s)
        for rec_idx, if_s, mad_s in zip(idxs, if_scores, mad_scores)
    }

    enriched = []
    counts = {
        'input': len(records),
        'scoreable': n_scoreable,
        'not_scoreable': len(records) - n_scoreable,
        'iforest_flagged': 0,
        'median_mad_flagged': 0,
        'rule_flagged': 0,
        'hybrid_or_flagged': 0,
    }

    for i, rec in enumerate(records):
        item = dict(rec)
        if stream == 'metric':
            item['entity'] = item.get('service') or item.get('host')
        rule_comp = evaluate_preview_rule(item, metric_threshold=metric_threshold)
        if rule_comp['flagged']:
            counts['rule_flagged'] += 1

        if i in score_by_idx:
            if_s, mad_s = score_by_idx[i]
            # Strict '>' for Isolation Forest and Median/MAD per AGENTS.md!
            if_flag = bool(if_s > if_threshold)
            mad_flag = bool(mad_s > mad_threshold)
            if if_flag:
                counts['iforest_flagged'] += 1
            if mad_flag:
                counts['median_mad_flagged'] += 1
            hybrid_flag = bool(if_flag or rule_comp['flagged'])
            if hybrid_flag:
                counts['hybrid_or_flagged'] += 1
            ml_components = {
                'model_id': MODEL_ID,
                'canonical_complete': False,
                'method': 'hybrid_or',
                'scoreable': True,
                'iforest': {
                    'score': if_s,
                    'threshold': if_threshold,
                    'comparator': '>',
                    'flagged': if_flag,
                    'score_direction': 'higher_is_more_anomalous',
                },
                'median_mad': {
                    'score': mad_s,
                    'threshold': mad_threshold,
                    'comparator': '>',
                    'flagged': mad_flag,
                    'mad_zero_policy': mad_policy,
                },
                'rule': rule_comp,
                'hybrid_or_flagged': hybrid_flag,
            }
        else:
            ml_components = {
                'model_id': MODEL_ID,
                'canonical_complete': False,
                'method': 'hybrid_or',
                'scoreable': False,
                'iforest': None,
                'median_mad': None,
                'rule': rule_comp,
                'hybrid_or_flagged': bool(rule_comp['flagged']),
            }
            if rule_comp['flagged']:
                counts['hybrid_or_flagged'] += 1

        item['preview_rule'] = rule_comp
        item['ml_analysis'] = ml_components
        enriched.append(item)

    return {
        'model_id': MODEL_ID,
        'canonical_complete': False,
        'seed': SEED,
        'n_estimators': N_ESTIMATORS,
        'max_samples': psi,
        'quantile': quantile,
        'feature_names': feature_names,
        'if_threshold': if_threshold,
        'mad_threshold': mad_threshold,
        'mad_zero_policy': mad_policy,
        'counts': counts,
        'items': enriched,
    }
