"""Bounded operator CLI for an existing local SQLite replay job."""
import argparse
import json
import time
from pathlib import Path

from poc.backend.schedule import ReplayStore


def run_worker(store, job_id, *, max_steps, wall_seconds):
    if (type(max_steps) is not int or not 1 <= max_steps <= 1000
            or type(wall_seconds) not in (int, float) or not 0 < wall_seconds <= 60):
        raise ValueError('worker limits out of range')
    deadline = time.monotonic() + wall_seconds
    next_due = time.monotonic()
    for _ in range(max_steps):
        job = store.get(job_id)
        if job is None:
            raise KeyError('job not found')
        if job['state'] != 'running':
            return job
        next_due = max(time.monotonic(), next_due + store.next_delay(job_id))
        remaining = deadline - time.monotonic()
        if remaining <= 0 or next_due - time.monotonic() >= remaining:
            return job
        time.sleep(max(0.0, next_due - time.monotonic()))
        job = store.step(job_id, 1)
    return store.get(job_id)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bounded, local schedule worker; only existing jobs')
    parser.add_argument('--state-root', required=True, type=Path)
    parser.add_argument('--job-id', required=True)
    parser.add_argument('--max-steps', required=True, type=int)
    parser.add_argument('--wall-seconds', required=True, type=float)
    args = parser.parse_args(argv)
    try:
        store = ReplayStore(args.state_root)
        result = run_worker(store, args.job_id, max_steps=args.max_steps, wall_seconds=args.wall_seconds)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(f'local replay rejected: {type(exc).__name__}')
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())