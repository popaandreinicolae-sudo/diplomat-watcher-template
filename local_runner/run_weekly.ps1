# Diplomat Watcher — runner local pentru Task Scheduler
# Apelat săptămânal (ex. vineri 15:30 Europe/Bucharest, configurabil)
#
# Incarca .env.local din acelasi folder, apoi ruleaza
# orchestrator-ul Python (runtime/run_weekly.py).

$ErrorActionPreference = "Stop"

# Localizare folder script (functioneaza din Task Scheduler unde cwd poate fi alt)
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptDir
$envFile = Join-Path $scriptDir ".env.local"
$pythonScript = Join-Path $repoRoot "runtime\run_weekly.py"

# Logging local — scrie totul intr-un fisier pe care-l poti deschide
$logDir = Join-Path $scriptDir "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir | Out-Null
}
$logFile = Join-Path $logDir ("run_" + (Get-Date -Format "yyyy-MM-dd_HH-mm-ss") + ".log")

Start-Transcript -Path $logFile -Append

try {
    Write-Output "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Diplomat Watcher pornit"
    Write-Output "ScriptDir: $scriptDir"
    Write-Output "RepoRoot:  $repoRoot"

    if (-not (Test-Path $envFile)) {
        Write-Error "Lipseste .env.local in $scriptDir. Copiaza .env.local.example si completeaza valorile."
        exit 1
    }

    # Incarca env vars din .env.local
    Get-Content $envFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#")) {
            $idx = $line.IndexOf("=")
            if ($idx -gt 0) {
                $name = $line.Substring(0, $idx).Trim()
                $value = $line.Substring($idx + 1).Trim()
                Set-Item -Path "Env:$name" -Value $value
            }
        }
    }

    Write-Output "Env vars incarcate. Apelez Python..."
    Write-Output ""

    # Asigura ca dependentele sunt instalate (idempotent)
    & python -m pip install --quiet "anthropic>=0.92.0" "httpx>=0.27.0"

    # Ruleaza orchestrator
    & python $pythonScript
    $exitCode = $LASTEXITCODE

    Write-Output ""
    Write-Output "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Python exit code: $exitCode"

    exit $exitCode
}
finally {
    Stop-Transcript
}
