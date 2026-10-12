#Requires -Version 7.0
<# Refresh the packaged HTML after editing docs/codrax-console-user-guide.md. #>
$ErrorActionPreference = 'Stop'
$guideProject = Split-Path -Parent $PSScriptRoot
$guideSource = Join-Path $guideProject 'docs/codrax-console-user-guide.md'
$guideTarget = Join-Path $guideProject 'src/perfsage/workbench/web/user-guide.html'
$guideTemplate = Get-Content -LiteralPath $guideTarget -Raw -Encoding utf8
$guideMarkdown = Get-Content -LiteralPath $guideSource -Raw -Encoding utf8
$guideBody = (ConvertFrom-Markdown -InputObject $guideMarkdown).Html
$guideBody = $guideBody -replace 'href="([a-z0-9-]+\.md)"', 'href="/help/reference/$1"'
$guideDigest = (Get-FileHash -LiteralPath $guideSource -Algorithm SHA256).Hash.ToLower()
$guideTemplate = $guideTemplate -replace '(name="guide-source-sha256" content=")[^"]+', ('${1}' + $guideDigest)
$guideStart = $guideTemplate.IndexOf('<main>') + '<main>'.Length
$guideEnd = $guideTemplate.LastIndexOf('<div class="watermark">')
if ($guideStart -lt 6 -or $guideEnd -lt $guideStart) { throw 'Invalid guide HTML template' }
$guideOutput = $guideTemplate.Substring(0, $guideStart) + $guideBody + $guideTemplate.Substring($guideEnd)
[System.IO.File]::WriteAllText($guideTarget, $guideOutput, [System.Text.UTF8Encoding]::new($false))
Write-Output 'Updated packaged Codrax user guide'
