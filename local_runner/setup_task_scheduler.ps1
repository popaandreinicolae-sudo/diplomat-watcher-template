# Inregistreaza task-ul "Diplomat Watcher Weekly" in Windows Task Scheduler.
# Ruleaza vineri la 15:30 (ora locala). Poti schimba trigger-ul mai jos.
#
# Cum se foloseste:
#   1. Asigura-te ca .env.local exista in acest folder (langa scriptul asta)
#   2. Deschide PowerShell ca Administrator (right-click -> Run as Administrator)
#   3. cd "C:\Users\<USERNAME>\Downloads\diplomat-watcher-template\local_runner"
#   4. powershell -ExecutionPolicy Bypass -File .\setup_task_scheduler.ps1
#
# Pentru a sterge task-ul:
#   Unregister-ScheduledTask -TaskName "Diplomat Watcher Weekly" -Confirm:$false

$ErrorActionPreference = "Stop"

$taskName = "Diplomat Watcher Weekly"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$runScript = Join-Path $scriptDir "run_weekly.ps1"

if (-not (Test-Path $runScript)) {
    Write-Error "Lipseste $runScript"
    exit 1
}

if (-not (Test-Path (Join-Path $scriptDir ".env.local"))) {
    Write-Error "Lipseste .env.local. Copiaza .env.local.example si completeaza valorile inainte de a continua."
    exit 1
}

# Sterge task-ul daca exista deja (idempotent)
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Output "Task '$taskName' exista deja. Il sterg si recreez..."
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}

# Action: ruleaza PowerShell cu scriptul nostru
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$runScript`""

# Trigger: vineri 15:30 (ora locala Windows = Europe/Bucharest pe sistemul tau)
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Friday -At "3:30PM"

# Settings: ruleaza chiar daca PC-ul a fost in sleep recent (StartWhenAvailable)
# si retry-uri daca eseaza prima oara
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries `
    -RestartCount 2 `
    -RestartInterval (New-TimeSpan -Minutes 30) `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

# Principal: ruleaza ca user-ul curent, fara nevoie de elevare
$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Limited

# Inregistreaza task-ul
Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Genereaza saptamanal raport pe teme configurabile prin Anthropic Managed Agents. Trimite mailul prin Gmail SMTP."

Write-Output ""
Write-Output "===================================================================="
Write-Output "  Task '$taskName' inregistrat cu succes."
Write-Output "===================================================================="
Write-Output ""
Write-Output "  Trigger:  Vineri 15:30 (ora locala Windows)"
Write-Output "  Comanda:  $runScript"
Write-Output "  User:     $env:USERNAME"
Write-Output ""
Write-Output "Pentru a-l rula manual ACUM (ca test):"
Write-Output "  Start-ScheduledTask -TaskName '$taskName'"
Write-Output ""
Write-Output "Pentru a vedea ultimul status:"
Write-Output "  Get-ScheduledTaskInfo -TaskName '$taskName'"
Write-Output ""
Write-Output "Pentru log-uri detaliate, vezi $scriptDir\logs\"
Write-Output ""
Write-Output "‼️  IMPORTANT: PC-ul tau trebuie sa fie ONLINE vinerea la 15:30."
Write-Output "    Daca PC-ul e off sau in sleep, taskul nu ruleaza."
Write-Output "    StartWhenAvailable = task se executa cand PC-ul revine online,"
Write-Output "    DAR DOAR DACA timpul de la trigger e < 24h."
