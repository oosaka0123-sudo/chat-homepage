# Kanto backup watchdog for a logged-on Windows maintenance PC.
# Cloud schedules remain primary. No credentials are stored in this file.
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$source = 'oosaka0123-sudo/kanto-surfer-ks'
$publisher = 'oosaka0123-sudo/chat-homepage'
$ids = @('kugenuma','yuigahama','oarai_onuki','kashima_hirai','katakai','ichinomiya','taito','onjuku','kamogawa_maruki')
$root = 'https://kanto.rss7.net/'
$now = [DateTimeOffset]::UtcNow
$today = $now.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
$tomorrow = $now.ToOffset([TimeSpan]::FromHours(9)).AddDays(1).ToString('yyyy-MM-dd')
$cache = '?watch=' + $now.ToUnixTimeSeconds()
$logDir = Join-Path $env:LOCALAPPDATA 'KS-KantoWatchdog'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$log = Join-Path $logDir 'watchdog.log'
if ((Test-Path $log) -and (Get-Item $log).Length -gt 1048576) { Move-Item $log ($log+'.previous') -Force }
function Note([string]$message) {
    $line = ([DateTimeOffset]::Now.ToString('o')) + ' ' + $message
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    Write-Output $line
}
function Invoke-KsGitHub([string[]]$Arguments) {
    $output = & gh.exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw 'GitHub CLI request failed' }
    return $output
}
function Runs([string]$repo,[string]$workflow) {
    return @(Invoke-KsGitHub @('run','list','-R',$repo,'--workflow',$workflow,'--branch','main','--limit','15','--json','databaseId,status,conclusion,createdAt,headSha') | ConvertFrom-Json)
}
try {
    $dates = @()
    $ok = $true
    foreach ($id in $ids) {
        $d = Invoke-RestMethod -Uri ($root+'data/'+$id+'.json'+$cache) -TimeoutSec 20
        $stamp = [DateTimeOffset]::Parse($d.generated_at)
        $dates += $stamp
        if ($d.spot.id -ne $id -or $d.daily.rows.Count -ne 10 -or $d.daily.rows[0].date -ne $today -or $stamp -gt $now.AddMinutes(5) -or $stamp -lt $now.AddHours(-2)) { $ok = $false }
    }
    $oldest = $dates | Sort-Object | Select-Object -First 1
    $unique = @($dates | ForEach-Object {$_.UtcDateTime.Ticks} | Sort-Object -Unique)
    $h = (Invoke-WebRequest -UseBasicParsing -Uri ($root+$cache) -TimeoutSec 20).Content
    if ($unique.Count -ne 1 -or $h -notmatch [regex]::Escape($today) -or $h -notmatch [regex]::Escape($tomorrow)) { $ok = $false }
    if ($ok) { Note ('HEALTHY 9/9; generated '+$oldest.ToString('o')); exit 0 }
    Note ('STALE_OR_INCONSISTENT; oldest '+$oldest.ToString('o'))
    if ($CheckOnly) { exit 2 }
    $p = Runs $publisher '432289517'
    if (@($p | Where-Object {$_.status -ne 'completed'}).Count) { Note 'Publisher already active'; exit 0 }
    $b = Runs $source '358167518'
    if (@($b | Where-Object {$_.status -ne 'completed'}).Count) { Note 'Source build already active'; exit 0 }
    $sha = (Invoke-KsGitHub @('api',('repos/'+$source+'/commits/main'),'--jq','.sha')).Trim()
    $ready = $b | Where-Object {$_.conclusion -eq 'success' -and $_.headSha -eq $sha -and [DateTimeOffset]::Parse($_.createdAt) -gt $now.AddMinutes(-90) -and [DateTimeOffset]::Parse($_.createdAt) -gt $oldest} | Select-Object -First 1
    if ($ready) {
        $result = Invoke-KsGitHub @('workflow','run','432289517','-R',$publisher,'--ref','main')
        Note ('DISPATCH publisher '+($result -join ' '))
    } else {
        $result = Invoke-KsGitHub @('workflow','run','358167518','-R',$source,'--ref','main')
        Note ('DISPATCH source '+($result -join ' '))
    }
    exit 0
} catch {
    Note ('ERROR '+$_.Exception.Message)
    exit 1
}
