"""Protect the living schedule checklist from the initial extraction helper."""
import importlib.util
from pathlib import Path

import pytest


def test_initial_generator_refuses_existing_assessment_without_touching_it(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / 'tools' / 'schedule_audit.py'
    spec = importlib.util.spec_from_file_location('schedule_audit_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    marker = tmp_path / 'SCHEDULE_MATRIX.json'
    original = b'[{"id":"current-accepted-scope","status":"DONE"}]\n'
    marker.write_bytes(original)
    monkeypatch.setattr(module, 'OUT', tmp_path)
    with pytest.raises(FileExistsError, match='initial schedule output already exists'):
        module.run()
    assert marker.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ['SCHEDULE_MATRIX.json']