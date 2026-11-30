# Claude Gallery - Windows Smoke Tests
# Run after installation to verify the server is working correctly.
# Usage: powershell -ExecutionPolicy Bypass -File tests\smoke.ps1
# Exit code 0 = all tests passed, 1 = one or more failed.

param([int]$Port = 7477, [int]$StartupTimeout = 20)

$base    = "http://127.0.0.1:$Port"
$passed  = 0
$failed  = 0
$results = @()

function Pass($name) {
    Write-Host "  PASS  $name" -ForegroundColor Green
    $script:passed++
    $script:results += @{ name=$name; ok=$true }
}
function Fail($name, $reason) {
    Write-Host "  FAIL  $name - $reason" -ForegroundColor Red
    $script:failed++
    $script:results += @{ name=$name; ok=$false; reason=$reason }
}

Write-Host ""
Write-Host "Claude Gallery Smoke Tests" -ForegroundColor Cyan
Write-Host "==========================" -ForegroundColor Cyan
Write-Host ""

# ── 1. Wait for server to start ───────────────────────────────────────
Write-Host "Waiting for server on port $Port..."
$deadline = (Get-Date).AddSeconds($StartupTimeout)
$up = $false
while ((Get-Date) -lt $deadline) {
    try {
        $r = Invoke-WebRequest -Uri $base -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($r.StatusCode -eq 200) { $up = $true; break }
    } catch {}
    Start-Sleep -Milliseconds 500
}
if (-not $up) {
    Write-Host "  FATAL  Server did not respond within ${StartupTimeout}s" -ForegroundColor Red
    exit 1
}
Write-Host "  Server is up." -ForegroundColor Green
Write-Host ""

# ── 2. GET / returns 200 and contains expected content ────────────────
try {
    $r = Invoke-WebRequest -Uri $base -UseBasicParsing -TimeoutSec 5
    if ($r.StatusCode -eq 200 -and $r.Content -match "Claude Gallery") {
        Pass "GET / returns 200 with gallery HTML"
    } else {
        Fail "GET / returns 200 with gallery HTML" "status=$($r.StatusCode), body missing 'Claude Gallery'"
    }
} catch { Fail "GET / returns 200 with gallery HTML" $_.Exception.Message }

# ── 3. GET /list returns valid JSON ───────────────────────────────────
try {
    $r = Invoke-WebRequest -Uri "$base/list" -UseBasicParsing -TimeoutSec 5
    $json = $r.Content | ConvertFrom-Json
    if ($r.StatusCode -eq 200 -and $json.PSObject.Properties.Name -contains "files") {
        Pass "GET /list returns valid JSON with 'files' key"
    } else {
        Fail "GET /list returns valid JSON with 'files' key" "missing 'files' key"
    }
} catch { Fail "GET /list returns valid JSON with 'files' key" $_.Exception.Message }

# ── 4. GET /notify?file=smoke-test.txt returns 200 ───────────────────
try {
    $r = Invoke-WebRequest -Uri "$base/notify?file=smoke-test.txt" -UseBasicParsing -TimeoutSec 5
    if ($r.StatusCode -eq 200) {
        Pass "GET /notify?file=smoke-test.txt returns 200"
    } else {
        Fail "GET /notify?file=smoke-test.txt returns 200" "status=$($r.StatusCode)"
    }
} catch { Fail "GET /notify?file=smoke-test.txt returns 200" $_.Exception.Message }

# ── 5. GET /files/nonexistent returns 404 ────────────────────────────
try {
    $r = Invoke-WebRequest -Uri "$base/files/does-not-exist-smoke.txt" -UseBasicParsing -TimeoutSec 5 -ErrorAction SilentlyContinue
    if ($r.StatusCode -eq 404) {
        Pass "GET /files/nonexistent returns 404"
    } else {
        Fail "GET /files/nonexistent returns 404" "status=$($r.StatusCode)"
    }
} catch [System.Net.WebException] {
    # WebException is thrown for 4xx/5xx in older PS versions
    $code = [int]$_.Exception.Response.StatusCode
    if ($code -eq 404) { Pass "GET /files/nonexistent returns 404" }
    else { Fail "GET /files/nonexistent returns 404" "status=$code" }
} catch { Fail "GET /files/nonexistent returns 404" $_.Exception.Message }

# ── 6. The built binary reports a real version ───────────────────────
# This runs against the installed .exe, so it is the only check that proves
# the release pipeline actually stamped the tag. Every release from v1.0.0
# through v2.2.0 shipped labelled "1.0.0" because nothing verified this.
try {
    $r = Invoke-WebRequest -Uri "$base/version" -UseBasicParsing -TimeoutSec 5
    $v = ($r.Content | ConvertFrom-Json).version
    if ($v -and $v -ne "0.0.0-dev") {
        Pass "GET /version reports a stamped release version ($v)"
    } else {
        Fail "GET /version reports a stamped release version" "version=$v"
    }
} catch { Fail "GET /version reports a stamped release version" $_.Exception.Message }

# ── 7. CLAUDE.md was injected ────────────────────────────────────────
$claudeMd = Join-Path $env:USERPROFILE ".claude\CLAUDE.md"
if (Test-Path $claudeMd) {
    $content = Get-Content $claudeMd -Raw
    if ($content -match "claude-gallery-start") {
        Pass "CLAUDE.md contains injected gallery instructions"
    } else {
        Fail "CLAUDE.md contains injected gallery instructions" "marker not found in $claudeMd"
    }
} else {
    Fail "CLAUDE.md contains injected gallery instructions" "$claudeMd does not exist"
}

# ── 8. The built server watches the folder ───────────────────────────
# A build that left watchdog out still runs, checking every 2 s instead; the
# log is the only place that difference shows.
$log = Join-Path ([Environment]::GetFolderPath('UserProfile')) "Documents\ClaudeGallery\gallery.log"
if ((Test-Path $log) -and ((Get-Content $log -Raw) -match "watching .* for changes")) {
    Pass "the server watches the artifacts folder"
} else {
    Fail "the server watches the artifacts folder" "no 'watching ... for changes' line in $log"
}

# ── Summary ───────────────────────────────────────────────────────────
Write-Host ""
Write-Host "Results: $passed passed, $failed failed" -ForegroundColor $(if ($failed -eq 0) { "Green" } else { "Red" })
Write-Host ""

if ($failed -gt 0) { exit 1 } else { exit 0 }
