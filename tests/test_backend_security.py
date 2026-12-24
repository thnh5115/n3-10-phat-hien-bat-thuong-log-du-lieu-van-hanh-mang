"""Negative security, schema and read-only integration tests."""
import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from poc.backend.app import ARTIFACT, create_app, load_public


def test_unknown_private_keys_and_component_tampering_are_rejected(tmp_path):
    source = json.loads(ARTIFACT.read_text(encoding='utf-8'))
    for mutation in ('label', 'evaluation', 'aggregate_score', 'if_comparator', 'rule_equality', 'hybrid_decision'):
        payload = copy.deepcopy(source)
        doc = payload['items'][0]
        if mutation == 'label':
            doc['label'] = True
        elif mutation == 'evaluation':
            doc['provenance']['evaluation'] = {'tp': 1}
        elif mutation == 'aggregate_score':
            doc['score'] = 0.8
        elif mutation == 'if_comparator':
            doc['components']['iforest']['comparator'] = '>='
        elif mutation == 'rule_equality':
            doc['components']['rule']['flagged'] = False
        else:
            doc['flagged'] = False
        path = tmp_path / 'bad.json'
        path.write_text(json.dumps(payload), encoding='utf-8')
        with pytest.raises((ValidationError, ValueError)):
            create_app(path)


def test_nonfinite_duplicate_ids_and_nonfinite_json_are_rejected(tmp_path):
    payload = json.loads(ARTIFACT.read_text(encoding='utf-8'))
    variants = [dict(items=payload['items'] * 2)]
    corrupted = copy.deepcopy(payload)
    corrupted['items'][0]['components']['iforest']['score'] = float('nan')
    variants.append(corrupted)
    for item in variants:
        path = tmp_path / 'bad.json'
        path.write_text(json.dumps(item), encoding='utf-8')
        with pytest.raises(ValueError):
            load_public(path)


def test_read_only_api_validation_and_absent_private_routes():
    with TestClient(create_app()) as client:
        for query in ('limit=0', 'limit=101', 'limit=invalid', 'stream=private'):
            assert client.get('/anomalies?' + query).status_code == 422
        assert client.get('/anomalies?stream=metric').json()['items'][0]['unit_id'] == 'metric-synthetic-01'
        assert client.get('/anomalies/log-synthetic-01').status_code == 200
        assert client.get('/anomalies/missing').status_code == 404
        for path in ('/evaluation-runs', '/labels', '/docs', '/redoc', '/openapi.json', '/static/private.json'):
            assert client.get(path).status_code == 404
        for path in ('/anomalies', '/reviews', '/ingest', '/evaluation-runs'):
            assert client.post(path, json={'label': True}).status_code in (404, 405)
        all_docs = client.get('/anomalies').text
        assert not any(word in all_docs.lower() for word in ('"label"', '"truth"', '"evaluation"'))
        assert all('score' not in doc for doc in client.get('/anomalies').json()['items'])


def test_ml_public_export_rejects_private_fields_before_projection(tmp_path):
    from poc.backend.app import PUBLIC_EXPORTS
    source = json.loads((PUBLIC_EXPORTS / 'anomalies.json').read_text(encoding='utf-8'))
    source['items'][0]['truth'] = True
    path = tmp_path / 'bad-export.json'
    path.write_text(json.dumps(source), encoding='utf-8')
    with pytest.raises(ValueError, match='unknown ML public field'):
        load_public(path)
    del source['items'][0]['truth']
    source['items'][0]['components']['rule']['label'] = True
    path.write_text(json.dumps(source), encoding='utf-8')
    with pytest.raises(ValueError, match='unsupported ML public components'):
        load_public(path)


def test_duplicate_object_keys_fail_closed(tmp_path):
    path = tmp_path / 'bad.json'
    path.write_text('{"items":[],"items":[]}', encoding='utf-8')
    with pytest.raises(ValueError, match='duplicate'):
        load_public(path)


def test_invalid_timezone_or_window_order_is_rejected(tmp_path):
    for start, end in [('2026-01-01T00:00:00', '2026-01-01T00:01:00+00:00'),
                       ('2026-01-01T00:02:00+00:00', '2026-01-01T00:01:00+00:00')]:
        payload = json.loads(ARTIFACT.read_text(encoding='utf-8'))
        payload['items'][0]['window'] = {'start': start, 'end': end}
        path = tmp_path / 'bad.json'
        path.write_text(json.dumps(payload), encoding='utf-8')
        with pytest.raises(ValueError):
            load_public(path)
