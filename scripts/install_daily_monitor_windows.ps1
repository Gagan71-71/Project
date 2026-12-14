$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Create the app environment first by running RUN_RESEARCH_WORKSPACE_WINDOWS.bat' }
$Script = Join-Path $Root 'scripts\run_project_monitor.py'
$Action = New-ScheduledTaskAction -Execute $Python -Argument $Script -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Daily -At 7:00AM
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName 'ResearchWorkspaceDailyMonitor' -Action $Action -Trigger $Trigger -Settings $Settings -Description 'Refresh saved research queries and citation graph snapshots' -Force | Out-Null
Write-Host 'Installed daily 7:00 AM Research Workspace monitor.'
