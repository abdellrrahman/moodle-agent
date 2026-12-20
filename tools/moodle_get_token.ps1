# Gets a Moodle mobile web-service token for moodle.fue.edu.eg and saves it to .env.
# You type your username and password here; they go only to moodle.fue.edu.eg over HTTPS
# and are never written to disk or shown. Only the resulting token is saved (MOODLE_TOKEN).
#
#   powershell -ExecutionPolicy Bypass -File tools\moodle_get_token.ps1

$ErrorActionPreference = "Stop"
$site = "https://moodle.fue.edu.eg"
$envFile = Join-Path (Split-Path $PSScriptRoot -Parent) ".env"

$user = Read-Host "FUE username (only the ID, without @fue.edu.eg)"
$secure = Read-Host "FUE password" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $pass = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    $resp = Invoke-RestMethod -Method Post -Uri "$site/login/token.php" -Body @{
        username = $user.Trim(); password = $pass; service = "moodle_mobile_app"
    }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    $pass = $null
}

if (-not $resp.token) {
    Write-Host "Moodle refused: $($resp.error) ($($resp.errorcode))" -ForegroundColor Red
    exit 1
}

$lines = @()
if (Test-Path $envFile) {
    $lines = @(Get-Content $envFile) | Where-Object { $_ -notmatch '^\s*(MOODLE_TOKEN|MOODLE_URL)\s*=' }
}
$lines = @($lines)  # a single line comes back as a string, and += would glue strings together
$lines += "MOODLE_URL=$site"
$lines += "MOODLE_TOKEN=$($resp.token)"
[IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object Text.UTF8Encoding($false)))  # no BOM
Write-Host "Saved MOODLE_TOKEN to $envFile (token not shown). You can close this window." -ForegroundColor Green
