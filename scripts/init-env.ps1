# Creates .env from .env.example, or adds keys that .env.example has and .env lacks.
# Values starting with "change-me" become random secrets; existing values are never changed.
$ErrorActionPreference = 'Stop'
function New-Secret { -join ((48..57) + (97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ }) }
function New-FernetKey {  # 32 random bytes, url-safe base64
    $b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    [Convert]::ToBase64String($b).Replace('+', '-').Replace('/', '_')
}

$existing = @{}
if (Test-Path .env) {
    Get-Content .env | Where-Object { $_ -match '^\s*([A-Z0-9_]+)=' } | ForEach-Object { $existing[$Matches[1]] = $true }
}

$added = @()
$lines = foreach ($line in Get-Content .env.example) {
    if ($line -match '^\s*([A-Z0-9_]+)=(.*)$' -and -not $existing.ContainsKey($Matches[1])) {
        $key, $value = $Matches[1], $Matches[2]
        if ($value -eq 'change-me-om-fernet') { $value = New-FernetKey }
        elseif ($value -eq 'change-me-om-admin') { $value = 'Om-' + (New-Secret) + '-A1' }  # meets OpenMetadata's password policy
        elseif ($value -like 'change-me*') { $value = New-Secret }
        $added += $key
        "$key=$value"
    }
}

if ($added.Count -gt 0) {
    if ((Test-Path .env) -and (Get-Content .env -Raw) -notmatch "`n$") { Add-Content -Encoding ascii .env '' }
    Add-Content -Encoding ascii .env $lines
    ".env: added $($added -join ', ')"
}
New-Item -ItemType Directory -Force data | Out-Null
