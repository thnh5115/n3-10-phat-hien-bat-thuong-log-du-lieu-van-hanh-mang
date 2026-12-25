# Schedule local source preview — operator runbook

## Gate and scope

Do not build an archive before the source handoff and explicit parent authorization. This runbook describes the later extracted-package procedure only. Do not overwrite historical artifacts. Templates/groups remain unavailable (HTTP 503) unless their implementation is actually included and verified; SQLite state is LOCAL_SQLITE, not OpenSearch.

## Windows: reproducible offline dependencies

Use an existing CPython **3.12.13** installation and the `uv` executable. Do not assume that `pip` belongs to the selected interpreter. Provide a separately authorized wheelhouse at `C:\approved-wheelhouse`; this archive contains the hash lock and wheel manifest, not the wheels, and asserts no redistribution/license rights. Confirm that the external wheelhouse has been verified against all 26 pinned distributions and the manifest before proceeding. Never download or fall back to an index.

Run from a new, empty directory in the operator's user workspace. The extracted archive root contains the `poc\` directory. Replace `C:\Users\<user>` with the actual user profile path; no foreign-home default is implied.

```cmd
where python
where uv
python --version
python -c "import sys; assert sys.version_info[:3] == (3,12,13), sys.version; print(sys.executable)"
uv venv --offline --no-python-downloads --python 3.12.13 .venv
uv pip install --python .venv\Scripts\python.exe --offline --no-index --only-binary=:all: --no-cache -r C:\approved-wheelhouse\requirements-hashlocked.txt
```

Use the lock located at `poc\deployment\w08\requirements-hashlocked.txt` if the external wheelhouse does not supply the identical reviewed lock. Verify the manifest identity before install. Stop if Python, uv, the authorized wheelhouse, or exact pinned wheels are unavailable; do not install packages online or into a shared environment.

## Tests from extracted root

Use the explicitly created interpreter; run the complete packaged test set without deselection. Do not promise that excluded historical/LAB suites passed; they are not packaged and do not occur in this test command.

```cmd
.venv\Scripts\python.exe -m pytest poc\tests -q
node --test poc\tests\schedule_ui.test.js poc\tests\point_rule_identity.test.js
```

The toy packager tests use their own temporary fixtures and are included in `poc\tests`. They test packaging controls only and do not establish app acceptance.

## Runtime commands (only after packaged-source QA authorization)

```cmd
.venv\Scripts\python.exe -m poc.backend.app --help
.venv\Scripts\python.exe -m poc.backend.app --host 127.0.0.1 --port 8000 --schedule-local --schedule-state-root "C:\Users\<user>\schedule-local-state" --point-rule-controls
.venv\Scripts\python.exe -m poc.ingestion.replay --state-root "C:\Users\<user>\schedule-local-state" --job-id "<actual-job-id>" --max-steps 100 --wall-seconds 5
```

Run state only in the operator's own workspace. Choose an unused state directory and do not write under `reports`, `.git`, an environment, or historical evidence. Controls must be explicitly enabled and are not representative of registered input. Record actual generated job identifiers and literal output. No LAB success, external database, shared auth, production, label, or evaluator claim follows from these commands; blocked template/group APIs stay blocked.

## Packaging note

The builder requires every production allowlist path, rejects duplicate/canonical aliases, unsafe path components (including Windows ADS), source symlinks/junctions, scanner hits and existing ZIP/sidecar targets. It enforces per-file and aggregate source-size bounds, verifies CRC/member bytes/source hashes/manifest, and emits a sibling sidecar containing independent archive and embedded-manifest SHA-256 values. Both output names are reserved without overwrite; if publication races/fails, only files created by this invocation are rolled back. Production output is confined to the new `poc\dist` path. This source handoff is not itself permission to build. The package is a local source preview, not release qualification or universal DLP certification.
