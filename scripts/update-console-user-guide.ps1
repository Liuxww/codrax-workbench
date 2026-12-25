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
$guideBytes = [System.Text.Encoding]::UTF8.GetBytes($guideMarkdown.Replace("`r`n", "`n"))
$guideDigest = (Get-FileHash -InputStream ([System.IO.MemoryStream]::new($guideBytes)) -Algorithm SHA256).Hash.ToLower()
$guideTemplate = $guideTemplate -replace '(name="guide-source-sha256" content=")[^"]+', ('${1}' + $guideDigest)
$guideStart = $guideTemplate.IndexOf('<main>') + '<main>'.Length
$guideEnd = $guideTemplate.LastIndexOf('<div class="watermark">')
if ($guideStart -lt 6 -or $guideEnd -lt $guideStart) { throw 'Invalid guide HTML template' }
$guideOutput = $guideTemplate.Substring(0, $guideStart) + $guideBody + $guideTemplate.Substring($guideEnd)
$guideType = ''
$guideGroups = foreach ($group in [regex]::Matches($guideBody, '<section aria-label="([^"]+)">([\s\S]*?)</section>')) {
    $section = $group.Groups[2].Value
    $type = if ($section.Contains('<video ')) { '视频示例' } else { '功能参考' }
    if ($type -ne $guideType) {
        '<p>' + $type + '</p>'
        $guideType = $type
    }
    '<details name="guide-category"><summary>' + $group.Groups[1].Value + '</summary>'
    foreach ($heading in [regex]::Matches($section, '<h2 id="([^"]+)">([^<]+)</h2>')) {
        '<a href="#' + $heading.Groups[1].Value + '">' + $heading.Groups[2].Value + '</a>'
    }
    '</details>'
}
$guideNav = '<aside><details class="directory" open><summary>操作目录<span></span></summary>' +
    '<nav aria-label="手册目录">' + ($guideGroups -join "`n") + '</nav></details></aside>'
$guideOutput = [regex]::Replace($guideOutput, '<aside>[\s\S]*?</aside>', [System.Text.RegularExpressions.MatchEvaluator]{param($match) $guideNav})
[System.IO.File]::WriteAllText($guideTarget, $guideOutput, [System.Text.UTF8Encoding]::new($false))
Write-Output 'Updated packaged codrax workbench user guide'
