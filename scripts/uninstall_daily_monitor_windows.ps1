Unregister-ScheduledTask -TaskName 'ResearchWorkspaceDailyMonitor' -Confirm:$false -ErrorAction SilentlyContinue
Write-Host 'Removed Research Workspace daily monitor task.'
