"""Build a new local pipeline preview with the reviewed bounded packager."""
import argparse
from pathlib import Path
from poc.tools import build_schedule_local as packager
from poc.tools.build_w08_point_rule import ALLOWLIST as BASE

EXTRA = '''poc/backend/schedule.py poc/contracts/schedule-local-v1.md
poc/ingestion/replay.py poc/storage/w08_snapshot.py
poc/tools/run_w08_pipeline.py poc/tools/build_pipeline_preview.py
poc/tools/build_schedule_local.py poc/tools/build_w08_point_rule.py poc/tools/w08_build_preview.py
poc/deployment/w08/PIPELINE_RUNBOOK.md
poc/tests/test_w08_qa_scope_b_v1.py poc/tests/test_schedule_replay.py
poc/tests/test_storage_w08_snapshot.py poc/tests/test_pipeline_package_scanner.py'''.split()

UI_LAB = '''poc/backend/derived.py
poc/lab/__init__.py poc/lab/cli.py poc/lab/derived.py
poc/fixtures/ml/schedule_lab_registration.json
poc/frontend/schedule.html poc/frontend/schedule.js poc/frontend/schedule.css
poc/tests/test_backend_schedule_lab.py poc/tests/test_schedule_lab.py
poc/tests/test_schedule_frontend.py poc/tests/schedule_ui.test.js'''.split()

UPGRADES = '''poc/backend/upgrade_status.py poc/backend/pipeline_status.py
poc/storage/pipeline_journal.py poc/frontend/upgrade-status.js
poc/tools/demo_local.py poc/tools/check_w08_release.py
poc/tests/test_backend_upgrades.py'''.split()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    # Explicit source scope, including the newly authorized UI/LAB integration.
    packager.ALLOWLIST=tuple((*BASE,*EXTRA,*UI_LAB,*UPGRADES))
    result=packager.build_archive(Path(__file__).resolve().parents[2],args.output)
    print(result)


if __name__=='__main__':main()
