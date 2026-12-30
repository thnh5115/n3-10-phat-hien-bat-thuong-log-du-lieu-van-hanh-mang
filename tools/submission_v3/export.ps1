param([string[]]$Names = @())
$ErrorActionPreference = 'Stop'
$n310Root = 'C:\Users\thnh2k5\project-n3-10\poc\reports\submission_v3_20261228'
$n310Docs = Join-Path $n310Root 'N3.10_HKDN_3.0\01_DOCX'
$n310Pdfs = Join-Path $n310Root 'N3.10_HKDN_3.0\02_PDF'
$n310Word = New-Object -ComObject Word.Application
$n310InitialCount = $n310Word.Documents.Count
if ($n310InitialCount -eq 0) { $n310Word.Visible = $false }
$n310Results = @()
try {
    foreach ($n310File in Get-ChildItem -LiteralPath $n310Docs -Filter '*.docx' | Where-Object { $Names.Count -eq 0 -or $_.Name -in $Names } | Sort-Object Name) {
        $n310Doc = $null
        try {
            $n310Doc = $n310Word.Documents.Open($n310File.FullName, $false, $false, $false)
            $n310Doc.Fields.Update() | Out-Null
            foreach ($n310Toc in $n310Doc.TablesOfContents) { $n310Toc.Update() }
            $n310Doc.Repaginate()
            $n310Doc.Save()
            $n310Target = Join-Path $n310Pdfs ($n310File.BaseName + '.pdf')
            $n310Doc.ExportAsFixedFormat($n310Target, 17)
            $n310Pages = $n310Doc.ComputeStatistics(2)
            $n310Results += [pscustomobject]@{name=$n310File.Name;pages=$n310Pages;pdf=$n310Target}
            Write-Output ($n310File.Name + ' : ' + $n310Pages + ' pages')
        } finally { if ($null -ne $n310Doc) { $n310Doc.Close(0); [Runtime.InteropServices.Marshal]::FinalReleaseComObject($n310Doc) | Out-Null } }
    }
} finally {
    if ($n310InitialCount -eq 0 -and $n310Word.Documents.Count -eq 0) { $n310Word.Quit() }
    [Runtime.InteropServices.Marshal]::FinalReleaseComObject($n310Word) | Out-Null
    $n310Results | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $n310Root 'internal\word_export.json') -Encoding utf8
}
