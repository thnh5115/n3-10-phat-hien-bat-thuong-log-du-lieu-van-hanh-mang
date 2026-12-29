# One-time setup for a fresh, verified OpenSearch 2.19.8 bundle. PowerShell 7.
using namespace System.Security.Cryptography
using namespace System.Security.Cryptography.X509Certificates
#Requires -Version 7.4
$ErrorActionPreference = 'Stop'
$state = (Resolve-Path "$PSScriptRoot/../../.phase2-opensearch").Path
$bundle = Join-Path $state 'opensearch-2.19.8'
$config = Join-Path $bundle 'config'
$security = Join-Path $config 'opensearch-security'
foreach ($item in @("$state/admin.secret","$config/root-ca.pem","$config/node.pem","$config/node-key.pem","$bundle/data","$state/opensearch.owned.json")) {
    if (Test-Path -LiteralPath $item) { throw 'Existing local installation. Refusing to reinitialize.' }
}
if (Select-String -Path "$config/opensearch.yml" -Pattern '^\s*[^#\s]') { throw 'Expected unconfigured bundle' }
$principal = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $state /inheritance:r /grant:r "${principal}:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE) { throw 'Unable to protect local state' }
$start = [DateTimeOffset]::UtcNow.AddMinutes(-10)
$caKey = [RSA]::Create(3072)
$caRequest = [CertificateRequest]::new('CN=N310 W08 Local CA', $caKey, [HashAlgorithmName]::SHA256, [RSASignaturePadding]::Pkcs1)
$caRequest.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($true,$false,0,$true))
$caRequest.CertificateExtensions.Add([X509KeyUsageExtension]::new([X509KeyUsageFlags]::KeyCertSign,$true))
$issuer = $caRequest.CreateSelfSigned($start,$start.AddYears(2))
$key = [RSA]::Create(3072)
$req = [CertificateRequest]::new('CN=localhost',$key,[HashAlgorithmName]::SHA256,[RSASignaturePadding]::Pkcs1)
$san = [SubjectAlternativeNameBuilder]::new()
$san.AddDnsName('localhost')
$san.AddIpAddress([IPAddress]::Loopback)
$req.CertificateExtensions.Add($san.Build())
$req.CertificateExtensions.Add([X509BasicConstraintsExtension]::new($false,$false,0,$true))
$usage = [OidCollection]::new()
foreach ($oid in '1.3.6.1.5.5.7.3.1','1.3.6.1.5.5.7.3.2') { $null = $usage.Add([Oid]::new($oid)) }
$req.CertificateExtensions.Add([X509EnhancedKeyUsageExtension]::new($usage,$false))
$leaf = $req.Create($issuer,$start,$start.AddYears(1),[RandomNumberGenerator]::GetBytes(16))
$chain = [X509Chain]::new()
$chain.ChainPolicy.TrustMode = 'CustomRootTrust'
$chain.ChainPolicy.CustomTrustStore.Add($issuer)
$chain.ChainPolicy.RevocationMode = 'NoCheck'
if (!$chain.Build($leaf) -or !$leaf.MatchesHostname('127.0.0.1') -or !$leaf.MatchesHostname('localhost')) { throw 'Invalid certificate chain or SAN' }
# The helper receives the random secret on stdin only. No plaintext command line.
$pwdLocal = [Convert]::ToHexString([RandomNumberGenerator]::GetBytes(24))
$env:TMP = $env:TEMP = $state
$digest = $pwdLocal | & "$bundle/jdk/bin/java.exe" -XX:-UsePerfData -Xmx96m -cp "$bundle/plugins/opensearch-security/*" "$PSScriptRoot/W08Hash.java" 2>$null
if ($LASTEXITCODE -or $digest -notmatch '^\$2[aby]\$12\$[./A-Za-z0-9]{53}$') { throw 'Local hashing failed' }
[IO.File]::WriteAllText("$config/root-ca.pem",$issuer.ExportCertificatePem())
[IO.File]::WriteAllText("$config/node.pem",$leaf.ExportCertificatePem())
[IO.File]::WriteAllText("$config/node-key.pem",$key.ExportPkcs8PrivateKeyPem())
[IO.File]::WriteAllText("$state/admin.secret",$pwdLocal)
$issuer.Dispose()
$caKey.Dispose()
$key.Dispose()
@"
_meta:
  type: internalusers
  config_version: 2
admin:
  hash: "$digest"
  reserved: true
  backend_roles: [w08_fixture]
"@ | Set-Content "$security/internal_users.yml" -Encoding utf8NoBOM
@'
_meta:
  type: rolesmapping
  config_version: 2
w08_fixture:
  backend_roles: [w08_fixture]
'@ | Set-Content "$security/roles_mapping.yml" -Encoding utf8NoBOM
@'
w08_fixture:
  cluster_permissions: ["cluster:monitor/health", "indices:data/write/bulk*"]
  index_permissions:
    - index_patterns: ["n310-w08-smoke", "n310-logs", "n310-metrics"]
      allowed_actions: ["create_index", "read", "indices:admin/get", "indices:admin/refresh", "indices:data/write/index*", "indices:data/write/bulk*"]
'@ | Add-Content "$security/roles.yml" -Encoding utf8NoBOM
@'
cluster.name: n310-local
node.name: n310-local
discovery.type: single-node
network.host: 127.0.0.1
http.port: 9200
transport.port: 9600
cluster.routing.allocation.disk.watermark.low: 8gb
cluster.routing.allocation.disk.watermark.high: 6gb
cluster.routing.allocation.disk.watermark.flood_stage: 4gb
plugins.security.disabled: false
plugins.security.allow_default_init_securityindex: true
plugins.security.nodes_dn: ["CN=localhost"]
plugins.security.ssl.transport.pemcert_filepath: node.pem
plugins.security.ssl.transport.pemkey_filepath: node-key.pem
plugins.security.ssl.transport.pemtrustedcas_filepath: root-ca.pem
plugins.security.ssl.transport.enforce_hostname_verification: true
plugins.security.ssl.http.enabled: true
plugins.security.ssl.http.pemcert_filepath: node.pem
plugins.security.ssl.http.pemkey_filepath: node-key.pem
plugins.security.ssl.http.pemtrustedcas_filepath: root-ca.pem
'@ | Set-Content "$config/opensearch.yml" -Encoding utf8NoBOM
Write-Output 'Local TLS chain and SAN verified, fixture-only access configured. No service started.'
