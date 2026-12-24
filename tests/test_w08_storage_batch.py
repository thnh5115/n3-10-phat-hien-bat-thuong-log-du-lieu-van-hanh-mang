import json
from pathlib import Path
import pytest
from poc.ingestion.w08_fixture import write_batch


def test_cli_batch_is_bounded_idempotent_and_rejects_unregistered(tmp_path):
    first = write_batch('w08-synthetic-v1', tmp_path)
    second = write_batch('w08-synthetic-v1', tmp_path)
    assert first == second
    assert first['run_id'] and first['data_mode'] == 'SYNTHETIC'
    assert first['log']['accepted'] >= 25 and first['metric']['accepted'] >= 25
    assert all(first[k]['input'] == sum(first[k][n] for n in ('accepted','quarantined','skipped','duplicates')) for k in ('log','metric'))
    manifest = json.loads((tmp_path / 'manifest.json').read_text())
    assert manifest == first
    with pytest.raises(ValueError):
        write_batch('../private', tmp_path)
    with pytest.raises(ValueError):
        write_batch('w08-synthetic-v1', tmp_path / 'missing')
