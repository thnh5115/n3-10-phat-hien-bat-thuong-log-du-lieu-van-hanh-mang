param(
  [Parameter(Mandatory=$true, Position=0)] [ValidateSet('start','status','verify','stop','cleanup')] [string]$Action
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$State = Join-Path $Root '.phase2-opensearch'
$BundleRoot = Join-Path $State 'opensearch-2.19.8'
$PidFile = Join-Path $State 'opensearch.owned.json'
$SecretFile = Join-Path $State 'admin.secret'
$CaFile = Join-Path $BundleRoot 'config/root-ca.pem'
$Client = Join-Path $Root 'tools/w08_opensearch_client.py'
$Python = Join-Path $Root 'backend/.venv/Scripts/python.exe'
$Java = Join-Path $BundleRoot 'jdk/bin/java.exe'
$Launcher = Join-Path $BundleRoot 'bin/opensearch.bat'
$Url = 'https://127.0.0.1:9200'

function Set-LocalAcl([string]$Path) {
  $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
  & icacls.exe $Path /inheritance:r /grant:r "$user`:(OI)(CI)F" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Failed to restrict ACL on $Path" }
}
function Set-UniqueYamlValues([string]$Path, [hashtable]$Values) {
  $lines = [Collections.Generic.List[string]]::new()
  foreach ($line in [IO.File]::ReadAllLines($Path)) { $lines.Add($line) }
  foreach ($key in $Values.Keys) {
    $positions = @()
    for ($i=0; $i -lt $lines.Count; $i++) {
      if ($lines[$i] -match ('^\s*' + [regex]::Escape($key) + '\s*:')) { $positions += $i }
    }
    if ($positions.Count -gt 1) { throw "Duplicate managed YAML key: $key" }
    $entry = "${key}: $($Values[$key])"
    if ($positions.Count -eq 1) { $lines[$positions[0]] = $entry } else { $lines.Add($entry) }
  }
  [IO.File]::WriteAllLines($Path, $lines, [Text.UTF8Encoding]::new($false))
}

function Set-BoundedHeap([string]$Path) {
  $lines = [Collections.Generic.List[string]]::new()
  foreach ($line in [IO.File]::ReadAllLines($Path)) { $lines.Add($line) }
  foreach ($flag in @('-Xms','-Xmx')) {
    $positions = @()
    for ($i=0; $i -lt $lines.Count; $i++) {
      if ($lines[$i] -match ('^' + $flag + '\S+')) { $positions += $i }
    }
    if ($positions.Count -ne 1) { throw "Expected exactly one $flag JVM setting" }
    $lines[$positions[0]] = "${flag}512m"
  }
  [IO.File]::WriteAllLines($Path, $lines, [Text.UTF8Encoding]::new($false))
}

function Get-Managed {
  if (-not (Test-Path -LiteralPath $PidFile)) { throw 'No managed process metadata' }
  $owned = [IO.File]::ReadAllText($PidFile) | ConvertFrom-Json
  if (-not $owned.pid -or -not $owned.creationDate -or -not $owned.executable -or -not $owned.commandLine) {
    throw 'Incomplete managed process metadata'
  }
  $created = if ($owned.creationDate -is [datetime]) { $owned.creationDate.ToString('o') } else { $owned.creationDate }
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($owned.pid)"
  if (-not $proc -or $proc.CreationDate.ToString('o') -ne $created -or
      $proc.ExecutablePath -ne $owned.executable -or $proc.CommandLine -ne $owned.commandLine -or
      $proc.ExecutablePath -ne $Java -or $proc.CommandLine -notlike "*$BundleRoot*") {
    throw 'Managed process identity mismatch; refusing action'
  }
  return $proc
}

function Invoke-Client([string]$Operation) {
  if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or
      -not (Test-Path -LiteralPath $Client -PathType Leaf) -or
      -not (Test-Path -LiteralPath $CaFile -PathType Leaf) -or
      -not (Test-Path -LiteralPath $SecretFile -PathType Leaf)) {
    throw 'Local Python, client, CA or protected secret missing; no network request made'
  }
  $env:N310_OPENSEARCH_URL = $Url
  $env:N310_OPENSEARCH_CA_FILE = $CaFile
  $env:N310_OPENSEARCH_SECRET_FILE = $SecretFile
  try {
    & $Python $Client $Operation
    if ($LASTEXITCODE -ne 0) { throw "OpenSearch $Operation failed" }
  } finally {
    Remove-Item Env:N310_OPENSEARCH_URL,Env:N310_OPENSEARCH_CA_FILE,Env:N310_OPENSEARCH_SECRET_FILE -ErrorAction SilentlyContinue
  }
}

New-Item -ItemType Directory -Force $State | Out-Null
switch ($Action) {
  start {
    if (Test-Path -LiteralPath $PidFile) {
      $prior = [IO.File]::ReadAllText($PidFile) | ConvertFrom-Json
      if ($prior.pid -and -not (Get-CimInstance Win32_Process -Filter "ProcessId=$($prior.pid)" -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $PidFile -Force
      } else {
        $proc = Get-Managed
        Write-Output "Managed OpenSearch already running PID=$($proc.ProcessId); no configuration changed"
        break
      }
    }
    if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port | Where-Object { $_ -in 9200,9600 }) {
      throw 'Port 9200 or 9600 occupied; refusing to launch or interfere'
    }
    if (-not (Test-Path $SecretFile)) { throw 'Protected project-local secret required; never rotate automatically' }
    foreach ($file in @($Launcher,$Java,$CaFile,$SecretFile,$Python,$Client)) {
      if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw 'Preconfigured project-local OpenSearch bundle, CA, secret and Python required; no installer or download performed'
      }
    }
    $freeMb = [math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
    Write-Output "Available RAM: $freeMb MiB (minimum 2500 MiB)"
    if ($freeMb -lt 2500) { throw 'Insufficient free memory for bounded 512 MiB heap plus native memory' }
    # Never run the demo security setup: only an already configured, approved local bundle is usable.
    Set-UniqueYamlValues (Join-Path $BundleRoot 'config/opensearch.yml') @{
      'cluster.name'='n310-local'; 'node.name'='n310-local'; 'discovery.type'='single-node'
      'network.host'='127.0.0.1'; 'http.port'='9200'; 'transport.port'='9600'
      'plugins.security.disabled'='false'
    }
    Set-BoundedHeap (Join-Path $BundleRoot 'config/jvm.options')
    Set-LocalAcl $State
    $config = Join-Path $BundleRoot 'config'
    $scratch = Join-Path $State 'tmp'
    New-Item -ItemType Directory -Force $scratch | Out-Null
    $stamp = [Guid]::NewGuid().ToString('N')
    # Scope environment to this dedicated runner process, never the user profile.
    $env:OPENSEARCH_JAVA_HOME = Join-Path $BundleRoot 'jdk'
    $env:OPENSEARCH_PATH_CONF = $config
    $env:OPENSEARCH_HOME = $BundleRoot
    $env:OPENSEARCH_TMPDIR = $env:TEMP = $env:TMP = $scratch
    $env:OPENSEARCH_JAVA_OPTS = "-XX:ActiveProcessorCount=2 -XX:-UsePerfData -Dn310.run=$stamp"
    foreach ($var in 'JAVA_TOOL_OPTIONS','JAVA_OPTS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','KEYSTORE_PASSWORD') {
      [Environment]::SetEnvironmentVariable($var,$null,'Process')
    }
    $launcherProc = Start-Process -FilePath $Launcher -WorkingDirectory $BundleRoot -PassThru -WindowStyle Hidden -ArgumentList '-s' `
      -RedirectStandardOutput (Join-Path $State "$stamp.log") `
      -RedirectStandardError (Join-Path $State "$stamp.err")
    $proc = $null
    for ($attempt=0; $attempt -lt 90; $attempt++) {
      $proc = Get-CimInstance Win32_Process -Filter "Name='java.exe'" |
        Where-Object { $_.ExecutablePath -eq $Java -and $_.CommandLine.Contains("-Dn310.run=$stamp") -and
          $_.CommandLine.Contains('org.opensearch.bootstrap.OpenSearch') } | Select-Object -First 1
      if ($proc -or $launcherProc.HasExited) { break }
      Start-Sleep -Milliseconds 500
    }
    if (-not $proc) { throw 'No tagged OpenSearch JVM identified; inspect launcher logs' }
    @{pid=$proc.ProcessId; creationDate=$proc.CreationDate.ToString('o'); executable=$proc.ExecutablePath;
      commandLine=$proc.CommandLine} | ConvertTo-Json -Compress | Set-Content -LiteralPath $PidFile -Encoding UTF8
    Write-Output "Managed OpenSearch Java PID=$($proc.ProcessId); verify separately"
  }
  status {
    $proc = Get-Managed
    Write-Output "Managed OpenSearch Java PID=$($proc.ProcessId) (local process identity only; no network request)"
  }
  verify {
    $proc = Get-Managed
    Invoke-Client 'health'
    Invoke-Client 'ensure-index'
    Invoke-Client 'put'
    Invoke-Client 'read'
    Invoke-Client 'query'
    Write-Output "W08 fixture preserved for restart/readback; managed PID=$($proc.ProcessId)"
  }
  cleanup {
    $null = Get-Managed
    Invoke-Client 'cleanup'
    Write-Output 'Deleted only explicitly owned W08 fixture index; service remains running'
  }
  stop {
    if (-not (Test-Path -LiteralPath $PidFile)) {
      Write-Output 'No managed OpenSearch receipt present; nothing to stop'
      break
    }
    $owned = [IO.File]::ReadAllText($PidFile) | ConvertFrom-Json
    if (-not $owned.pid -or -not $owned.creationDate -or -not $owned.executable -or -not $owned.commandLine) {
      throw 'Incomplete managed process metadata'
    }
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$($owned.pid)" -ErrorAction SilentlyContinue
    if (-not $existing) {
      Remove-Item -LiteralPath $PidFile -Force
      Write-Output "Managed Java PID=$($owned.pid) already exited; cleaned stale receipt, fixture index and volume preserved"
      break
    }
    $proc = Get-Managed
    $targetPid = [int]$proc.ProcessId
    Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
    for ($w = 0; $w -lt 60; $w++) {
      if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) { break }
      Start-Sleep -Milliseconds 500
    }
    if (Get-Process -Id $targetPid -ErrorAction SilentlyContinue) { throw "JVM still running" }
    if (Test-Path -LiteralPath $PidFile) { Remove-Item -LiteralPath $PidFile -Force }
    Write-Output "Stopped managed Java PID=$targetPid; fixture index and volume preserved"
  }
}
