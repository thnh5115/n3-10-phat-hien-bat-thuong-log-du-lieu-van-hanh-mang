param([Parameter(Mandatory=$true)][string]$InputDir,[Parameter(Mandatory=$true)][string]$OutputDir)
$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$n310Word=New-Object -ComObject Word.Application
$n310Initial=$n310Word.Documents.Count
if ($n310Initial -eq 0) {$n310Word.Visible=$false}
try {
 foreach ($n310File in Get-ChildItem -LiteralPath $InputDir -Filter '*.docx') {
  $n310Doc=$null
  try {
   $n310Doc=$n310Word.Documents.Open($n310File.FullName,$false,$true,$false)
   $n310Doc.ExportAsFixedFormat((Join-Path $OutputDir ($n310File.BaseName+'.pdf')),17)
   Write-Output ($n310File.Name+': '+$n310Doc.ComputeStatistics(2)+' pages')
  } finally {if ($null -ne $n310Doc) {$n310Doc.Close(0);[Runtime.InteropServices.Marshal]::FinalReleaseComObject($n310Doc)|Out-Null}}
 }
} finally {if ($n310Initial -eq 0 -and $n310Word.Documents.Count -eq 0) {$n310Word.Quit()};[Runtime.InteropServices.Marshal]::FinalReleaseComObject($n310Word)|Out-Null}
