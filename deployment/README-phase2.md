# N3.10 Phase 2 local OpenSearch

Official Windows ZIP fallback (pinned OpenSearch 2.19.8, bundled JDK, security demo TLS enabled). Windows Docker Engine is attempted first by the launcher; no permission escalation or daemon startup is attempted.

- Launch: `poc/deployment/phase2-opensearch.ps1 start`
- Health + TLS verified write/read/query + restart: same script `verify`
- Stop process: `stop`; removes no data. `destroy` is deliberately absent.
- Data/archive/runtime reside under ignored `poc/.phase2-opensearch/`; secret is generated locally with restrictive ACL and never printed. Do not commit this directory.
- Service stays on loopback HTTPS 127.0.0.1:9200. ZIP demo certificates are self-signed; verification uses the exact generated root CA in the OpenSearch config, not insecure TLS.
- Heap max 512 MB, single node, measured only with this bounded smoke workload. No production, LAN, or dataset acceptance claim.

Requirements: Windows PowerShell, .NET archive support, outbound download access to official artifacts.opensearch.org. Docker Compose path requires an already-running Docker engine and externally supplied secure `.env`; ZIP fallback does not require Docker or global Java.
