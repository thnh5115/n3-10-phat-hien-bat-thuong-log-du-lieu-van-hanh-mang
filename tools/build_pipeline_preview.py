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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    # Explicit reviewed source scope. Incomplete LAB/UI branches are not copied.
    packager.ALLOWLIST=tuple(dict.fromkeys((*BASE,*EXTRA)))
    result=packager.build_archive(Path(__file__).resolve().parents[2],args.output)
    print(result)


if __name__=='__main__':main()
