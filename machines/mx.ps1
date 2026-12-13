# mx - one front door for the four hosts. Facts come from the hosts, never from this file.
# No param block on purpose: -File and friends stay literal and never hit PowerShell binding.

# Continue, not Stop: native ssh writes to stderr on every failed host, and with Stop
# PowerShell would turn that into a terminating error and abort the whole status table.
$ErrorActionPreference = 'Continue'
try { $OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch {}
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch {}

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$argv = @($args | ForEach-Object { [string]$_ })

function Read-Machine([string]$name) {
    $f = Join-Path $Here "$name.env"
    if (-not (Test-Path -LiteralPath $f)) { return $null }
    $h = @{ Name = $name }
    foreach ($line in Get-Content -LiteralPath $f) {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith('#')) { continue }
        $i = $t.IndexOf('=')
        if ($i -lt 1) { continue }
        $h[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim()
    }
    return $h
}

function Get-MachineNames {
    Get-ChildItem $Here -Filter '*.env' | ForEach-Object { $_.BaseName } | Sort-Object
}

function Invoke-Remote($m, [string]$remote) {
    $a = @('-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8')
    if ($m['MX_PORT']) { $a += @('-p', $m['MX_PORT']) }
    $a += $m['MX_SSH']
    if ($remote) { $a += $remote }
    # Native stderr arrives as ErrorRecords; keep their message and drop the
    # "At mx.ps1:36 char:13" decoration PowerShell would otherwise render.
    $lines = & ssh @a 2>&1 | ForEach-Object {
        if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
    }
    return [pscustomobject]@{ Exit = $LASTEXITCODE; Text = (($lines -join "`n").Trim()) }
}

# The probe is deliberately one round trip: cd, then report what is actually there.
$probe = @'
cd "__REPO__" 2>/dev/null || { echo "STATE=norepo"; exit 3; }
echo "HEAD=$(git rev-parse --short HEAD 2>/dev/null || echo -)"
echo "BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo -)"
echo "DIRTY=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')"
echo "GIT=$(git --version 2>/dev/null | sed 's/^git version //')"
echo "PY=$( (python3 -V 2>&1 || echo -) | head -1 | sed 's/^Python //')"
if command -v sbatch >/dev/null 2>&1; then echo "SCHED=slurm"
elif command -v dsub >/dev/null 2>&1; then echo "SCHED=donau"
else echo "SCHED=none"; fi
'@

function Get-Status($m) {
    $row = [ordered]@{ host = $m['Name']; reach = '?'; head = '-'; branch = '-'; dirty = '-'; git = '-'; py = '-'; sched = '-' }
    if (-not $m['MX_SSH']) {
        $repo = $m['MX_REPO']
        if (-not (Test-Path -LiteralPath $repo)) { $row.reach = 'no repo'; return [pscustomobject]$row }
        $row.reach = 'local'
        $row.head = (& git -C $repo rev-parse --short HEAD 2>&1)
        $row.branch = (& git -C $repo rev-parse --abbrev-ref HEAD 2>&1)
        $row.dirty = @(& git -C $repo status --porcelain 2>&1 | Where-Object { $_ }).Count
        $row.git = (& git --version 2>&1) -replace '^git version ', ''
        try { $row.py = (& python --version 2>&1) -replace '^Python ', '' } catch { $row.py = '-' }
        return [pscustomobject]$row
    }
    $cmd = $probe.Replace('__REPO__', $m['MX_REPO'])
    $r = Invoke-Remote $m $cmd
    if ($r.Exit -ne 0) {
        # One word in the table; the full ssh text is what `mx doctor` is for.
        $row.reach = if ($r.Text -match 'Host key verification failed') { 'hostkey' }
                     elseif ($r.Text -match 'Permission denied') { 'auth' }
                     elseif ($r.Text -match 'timed out|Could not resolve|Connection refused') { 'network' }
                     else { 'fail' }
        return [pscustomobject]$row
    }
    $row.reach = 'ok'
    foreach ($line in ($r.Text -split "`r?`n")) {
        if ($line -match '^(HEAD|BRANCH|DIRTY|GIT|PY|SCHED)=(.*)$') {
            $k = $Matches[1].ToLower(); $v = $Matches[2]
            if ($k -eq 'branch') { $row.branch = $v } else { $row[$k] = $v }
        }
    }
    return [pscustomobject]$row
}

function Select-Machines([string[]]$names) {
    if (-not $names -or $names.Count -eq 0) { return @(Get-MachineNames) }
    $out = @()
    foreach ($n in $names) {
        if (-not (Read-Machine $n)) { Write-Host "unknown machine: $n (try: $((Get-MachineNames) -join ', '))"; return @() }
        $out += $n
    }
    return $out
}

function Show-Status([string[]]$names) {
    $rows = @()
    foreach ($n in (Select-Machines $names)) { $rows += Get-Status (Read-Machine $n) }
    if ($rows.Count) { $rows | Format-Table -AutoSize | Out-String | Write-Host }
}

function Show-Doctor([string]$name) {
    $m = Read-Machine $name
    if (-not $m) { Write-Host "unknown machine: $name"; exit 2 }
    Write-Host "host   : $name ($(if ($m['MX_SSH']) { $m['MX_SSH'] } else { 'local' }))"
    Write-Host "repo   : $($m['MX_REPO'])"
    if (-not $m['MX_SSH']) { Write-Host 'local  : nothing to dial'; Show-Status @($name); return }
    $r = Invoke-Remote $m $probe.Replace('__REPO__', $m['MX_REPO'])
    if ($r.Exit -eq 0) {
        Write-Host 'reach  : ok'
        ($r.Text -split "`r?`n" | Where-Object { $_ }) | ForEach-Object { Write-Host "  $_" }
        return
    }
    Write-Host 'reach  : FAILED'
    if ($r.Text -match 'Host key verification failed') {
        Write-Host ''
        Write-Host '  The login node now presents a different host key.'
        Write-Host '  Confirm the new fingerprint out of band first, then: ssh-keygen -R <host>'
        Write-Host '  Do not fall back to StrictHostKeyChecking=no.'
    }
    ($r.Text -split "`r?`n" | Where-Object { $_ } | Select-Object -First 4) | ForEach-Object { Write-Host "  $_" }
    exit 1
}

function Invoke-Run([string]$name, [string[]]$rest) {
    $m = Read-Machine $name
    if (-not $m) { Write-Host "unknown machine: $name"; exit 2 }
    if (-not $m['MX_SSH']) { Write-Host 'local: mx run is for remote hosts; just run it here'; exit 2 }
    $fileMode = $false; $payload = @()
    for ($i = 0; $i -lt $rest.Count; $i++) {
        if ($rest[$i] -eq '-File') { $fileMode = $true; continue }
        $payload += $rest[$i]
    }
    if ($fileMode) {
        $path = $payload[0]
        if (-not (Test-Path -LiteralPath $path)) { Write-Host "no such file: $path"; exit 2 }
        try { $full = (Resolve-Path -LiteralPath $path).Path } catch { Write-Host "cannot resolve: $path"; exit 2 }
        # Normalise to LF and drop a BOM, then base64: bash must not see \r or \ufeff,
        # and base64 sidesteps quoting and PowerShell stdin encoding.
        $text = [IO.File]::ReadAllText($full, [Text.Encoding]::UTF8).TrimStart([char]0xFEFF)
        $text = $text -replace "`r`n", "`n" -replace "`r", "`n"
        $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($text))
        $remote = "echo '$b64' | base64 -d | bash"
    } else {
        $remote = $payload -join ' '
        if (-not $remote) { Write-Host 'nothing to run'; exit 2 }
    }
    & ssh -o BatchMode=yes -o ConnectTimeout=8 $m['MX_SSH'] $remote
    exit $LASTEXITCODE
}

function Invoke-Copy([string]$name, [string]$src, [string]$dst, [bool]$up) {
    $m = Read-Machine $name
    if (-not $m) { Write-Host "unknown machine: $name"; exit 2 }
    if (-not $m['MX_SSH']) { Write-Host 'local: use Copy-Item'; exit 2 }
    $h = $m['MX_SSH']
    if ($up) { & scp -q -o BatchMode=yes $src "${h}:$dst" } else { & scp -q -o BatchMode=yes "${h}:$src" $dst }
    if ($LASTEXITCODE -eq 0) { Write-Host "copied $src -> $dst" }
    exit $LASTEXITCODE
}

# ---- dispatch -------------------------------------------------------------
$cmd = if ($argv.Count -gt 0) { $argv[0] } else { 'status' }
# Assign in two steps: an if-expression unrolls output, so a one-element @() would
# collapse to a scalar and $rest[0] would index a character.
$rest = @()
if ($argv.Count -gt 1) { $rest = @($argv[1..($argv.Count - 1)]) }

switch ($cmd) {
    'status' { Show-Status $rest }
    'doctor' { if (-not $rest) { Write-Host 'usage: mx doctor <machine>'; exit 2 }; Show-Doctor $rest[0] }
    'run'    { if ($rest.Count -lt 2) { Write-Host 'usage: mx run <machine> (-File <path> | <command>)'; exit 2 }
               Invoke-Run $rest[0] $rest[1..($rest.Count - 1)] }
    'put'    { if ($rest.Count -lt 3) { Write-Host 'usage: mx put <machine> <local> <remote>'; exit 2 }
               Invoke-Copy $rest[0] $rest[1] $rest[2] $true }
    'get'    { if ($rest.Count -lt 3) { Write-Host 'usage: mx get <machine> <remote> <local>'; exit 2 }
               Invoke-Copy $rest[0] $rest[1] $rest[2] $false }
    'hosts'  { Get-MachineNames }
    default  { Write-Host 'mx status | doctor <m> | run <m> (-File f | cmd) | put <m> l r | get <m> r l | hosts'; exit 2 }
}
