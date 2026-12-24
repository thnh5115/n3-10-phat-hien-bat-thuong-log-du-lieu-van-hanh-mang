# W08 Independent Clean-Environment Runbook (Windows)

Scope: project-local Python environment and previously backed-up source-local baseline ZIP only. This is not a build of current W08 code and does not establish current-source acceptance. Do not start/stop services, use OpenSearch, or run tests against concurrently edited BE/FE source.

## Environment already prepared

From repository root:

```sh
uv venv --python 'C:/Users/thnh2k5/project-n3-10/poc/backend/.venv/Scripts/python.exe' 'C:/Users/thnh2k5/project-n3-10/.w08-envs/backend'
uv pip install --offline --python 'C:/Users/thnh2k5/project-n3-10/.w08-envs/backend/Scripts/python.exe' -r 'C:/Users/thnh2k5/project-n3-10/poc/backend/requirements.lock.txt'
```

The lock file is a pinned-version `pip freeze` snapshot, not a hash-locked resolution; installed packages were resolved from the local uv cache. Do not infer cross-platform/repository reproducibility from this alone. Use only `.w08-envs/backend` for this isolated check. Existing/system environments must remain untouched.

## Baseline artifact verification (not yet run)

After authorization to run the needed local script/commands, first verify the archive identity against the recorded backup manifest, check member allowlist/CRC before extraction, extract only to `.w08-envs/artifact-baseline`, inspect documented deselections, then run compile/import and TestClient-only tests with the new interpreter. The input must be the backed-up `poc/backups/w08/20261220T022907/dist/n3.10-phase2-source-local.zip`, never live BE/FE source. Do not start an application daemon, OpenSearch, or use insecure TLS. Save command output and exits in the report; label any pass as baseline-artifact-only.

## Current-source build and eventual runtime handoff (QA gated; NOT authorized/executed here)

1. Obtain QA/Director handoff that BE/FE edits are stable and a specific source snapshot is identified.
2. Record source file hashes and environment/interpreter/package snapshot. Resolve/hashlock the declared dependencies as a separately reviewed reproducibility change; the current snapshot is not sufficient for a hash-reproducible build.
3. Only after that handoff, build to a new uniquely named output (never overwrite either existing ZIP); verify ZIP member allowlist, uniqueness, CRC, source/member byte equality, manifest readback and secret checks; extract fresh and run the exact documented smoke/tests with imports resolving inside extraction.
4. Runtime is optional and separate: use documented local-only manual start/stop with bounded loopback binding, synthetic/public-safe fixture only, no private evaluation data, and no TLS verification bypass. OpenSearch remains independently approval-gated; no mock substituted for live evidence.
5. Report build, artifact, runtime and OpenSearch evidence separately. Missing optional data stays missing; do not describe the resulting checks as full product acceptance.
