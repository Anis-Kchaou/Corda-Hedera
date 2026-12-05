# Load the project .env into the current PowerShell session.
# Usage (from anywhere):  . D:\tarek\Corda-Hedera\scripts\load-env.ps1
# Note the leading dot: it keeps the variables in your terminal.

$envFile = Join-Path $PSScriptRoot "..\.env"
Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        $value = ($Matches[2] -replace '\s+#.*$', '').Trim().Trim('"')
        [Environment]::SetEnvironmentVariable($Matches[1], $value, 'Process')
        Write-Host "  $($Matches[1]) loaded"
    }
}
