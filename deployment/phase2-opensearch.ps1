param(
  [Parameter(Mandatory=$true, Position=0)] [ValidateSet('start','status','verify','stop','cleanup')] [string]$Action
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$State = Join-Path $Root '.phase2-opensearch'
$Home = Join-Path $State 'opensearch-2.19.8'
$PidFile = Join-Path $State 'opensearch.owned.json'
$SecretFile = Join-Path $State 'admin.secret'
$CaFile = Join-Path $Home 'config/root-ca.pem'
$Client = Join-Path $Root 'tools/w08_opensearch_client.py'
$Python = Join-Path $Root 'backend/.venv/Scripts/python.exe'
$Java = Join-Path $Home 'jdk/bin/java.exe'
$Launcher = Join-Path $Home 'bin/opensearch.bat'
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
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($owned.pid)"
  if (-not $proc -or $proc.CreationDate.ToString('o') -ne $owned.creationDate -or
      $proc.ExecutablePath -ne $owned.executable -or $proc.CommandLine -ne $owned.commandLine -or
      $proc.ExecutablePath -ne $Java -or $proc.CommandLine -notlike "*$Home*") {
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
      $proc = Get-Managed
      Write-Output "Managed OpenSearch already running PID=$($proc.ProcessId); no configuration changed"
      break
    }
    if (Get-NetTCPConnection -LocalPort 9200 -State Listen -ErrorAction SilentlyContinue) {
      throw 'Port 9200 occupied; refusing to launch or interfere'
    }
    if (-not (Test-Path $SecretFile)) { throw 'Protected project-local secret required; never rotate automatically' }
    foreach ($file in @($Launcher,$Java,$CaFile,$SecretFile,$Python,$Client)) {
      if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw 'Preconfigured project-local OpenSearch bundle, CA, secret and Python required; no installer or download performed'
      }
    }
    $freeMb = [math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
    if ($freeMb -lt 2500) { throw 'Insufficient free memory for bounded 512 MiB heap plus native memory' }
    # Never run the demo security setup: only an already configured, approved local bundle is usable.
    Set-UniqueYamlValues (Join-Path $Home 'config/opensearch.yml') @{
      'cluster.name'='n310-local'; 'node.name'='n310-local'; 'discovery.type'='single-node'
      'network.host'='127.0.0.1'; 'http.port'='9200'; 'transport.port'='9600'
      'plugins.security.disabled'='false'
    }
    Set-BoundedHeap (Join-Path $Home 'config/jvm.options')
    $env:OPENSEARCH_JAVA_HOME = Join-Path $Home 'jdk'
    try {
      $launcherProc = Start-Process -FilePath $Launcher -WorkingDirectory $Home -PassThru `
        -RedirectStandardOutput (Join-Path $State 'opensearch.log') `
        -RedirectStandardError (Join-Path $State 'opensearch.err')
    } finally { Remove-Item Env:OPENSEARCH_JAVA_HOME -ErrorAction SilentlyContinue }
    $proc = $null
    for ($attempt=0; $attempt -lt 30; $attempt++) {
      $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($launcherProc.Id)" -ErrorAction SilentlyContinue)
      $proc = $children | Where-Object { $_.ExecutablePath -eq $Java -and $_.CommandLine -like "*$Home*" } | Select-Object -First 1
      if ($proc) { break }
      Start-Sleep -Milliseconds 500
    }
    if (-not $proc) { throw 'Could not identify project Java child; no PID metadata saved; inspect launcher manually' }
    @{pid=$proc.ProcessId; creationDate=$proc.CreationDate.ToString('o'); executable=$proc.ExecutablePath;
      commandLine=$proc.CommandLine} | ConvertTo-Json -Compress | Set-Content -LiteralPath $PidFile -Encoding UTF8
    Set-LocalAcl $State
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
    $proc = Get-Managed
    Stop-Process -Id $proc.ProcessId -ErrorAction Stop
    Remove-Item -LiteralPath $PidFile -Force
    Write-Output "Stopped managed Java PID=$($proc.ProcessId); fixture index and volume preserved"
  }
}
