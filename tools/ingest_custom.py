"""CLI tool to ingest a local custom CSV/JSONL log or metric file into OpenSearch.

Writes strictly into isolated indices n310-custom-logs / n310-custom-metrics over
verified TLS loopback OpenSearch; never touches registered n310-logs / n310-metrics.
"""
import argparse
import json
from pathlib import Path

from poc.backend.custom_intake import normalize_custom_text
from poc.ingestion.pipeline import KINDS, MAX_BYTES, MAX_ROWS
from poc.storage.custom_intake import SqliteCustomStore, local_custom_opensearch_store
from poc.storage.opensearch import StorageError


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Ingest a bounded local CSV/JSONL file into custom OpenSearch indices'
    )
    parser.add_argument('--input', type=Path, help='Absolute or workspace-relative local .jsonl or .csv file')
    parser.add_argument('--stream', choices=('log', 'metric'), help='Stream type (log or metric)')
    parser.add_argument('--source-id', help='Source identifier (e.g. my-app-logs)')
    parser.add_argument('--source-kind', choices=sorted(KINDS), default='SYNTHETIC', help='Explicit data classification')
    parser.add_argument('--authorized-local', action='store_true', help='Required when --source-kind=VNPT_AUTHORIZED')
    parser.add_argument('--storage', choices=('sqlite', 'opensearch'), default='opensearch', help='Target backend: opensearch (requires role permission on n310-custom-*) or sqlite')
    parser.add_argument('--state-root', type=Path, help='Project-confined state directory when --storage=sqlite')
    parser.add_argument('--ca-file', type=Path, help='Optional CA certificate file (defaults to local OpenSearch CA)')
    parser.add_argument('--secret-file', type=Path, help='Optional protected credential file')
    parser.add_argument('--list-sources', action='store_true', help='List custom sources currently stored')
    parser.add_argument('--delete-source', metavar='STREAM:SOURCE_ID', help='Delete one custom source (e.g. log:my-app)')
    args = parser.parse_args(argv)

    if args.storage == 'sqlite':
        root = args.state_root or (Path(__file__).resolve().parents[2] / '.n310-custom-intake-state')
        store = SqliteCustomStore(root)
    else:
        store = local_custom_opensearch_store(args.ca_file, args.secret_file)

    try:
        if args.list_sources:
            store.health()
            print(json.dumps({'storage_backend': store.storage_backend, 'sources': store.list_sources()}, indent=2))
            return 0

        if args.delete_source:
            if ':' not in args.delete_source:
                parser.error('--delete-source must use STREAM:SOURCE_ID format')
            stream, source_id = args.delete_source.split(':', 1)
            if stream not in ('log', 'metric') or not source_id:
                parser.error('invalid STREAM:SOURCE_ID')
            res = store.clear_source(stream, source_id)
            print(json.dumps(res, indent=2))
            return 0

        if not args.input or not args.stream or not args.source_id:
            parser.error('--input, --stream, and --source-id are required for ingestion')

        path = args.input.resolve()
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in ('.jsonl', '.csv'):
            parser.error('input must be an existing regular .jsonl or .csv file')
        if path.stat().st_size > MAX_BYTES:
            parser.error(f'input exceeds maximum size ({MAX_BYTES} bytes)')
        content = path.read_text(encoding='utf-8')
        fmt = path.suffix.lower().lstrip('.')
        normalized = normalize_custom_text(
            content,
            fmt=fmt,
            stream=args.stream,
            source_id=args.source_id,
            source_kind=args.source_kind,
            authorized_local=args.authorized_local,
            max_bytes=MAX_BYTES,
            max_rows=MAX_ROWS,
        )
        stored = store.ingest_batch(args.stream, normalized['records'])
        summary = {
            'storage_backend': stored['storage_backend'],
            'index': stored['index'],
            'stream': args.stream,
            'source_id': args.source_id,
            'source_kind': args.source_kind,
            'file_sha256': normalized['file_sha256'],
            'counts': {**normalized['counts'], 'acked': stored['acked']},
            'quarantine_preview': normalized['quarantine'][:20],
        }
        print(json.dumps(summary, indent=2))
        return 0
    except (ValueError, OSError, StorageError) as exc:
        parser.error(f'custom ingest failed: {exc}')


if __name__ == '__main__':
    raise SystemExit(main())
