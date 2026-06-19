# Windows scheduled tasks for Video Toolkit

Local URL: http://127.0.0.1:8001/
Health URL: http://127.0.0.1:8001/health
Project path: C:\Users\Admin\Desktop\video_toolkit

## Scripts

- Start script: `C:\Users\Admin\Desktop\video_toolkit\scripts\windows\Start-VideoToolkit.ps1`
- Monitor script: `C:\Users\Admin\Desktop\video_toolkit\scripts\windows\Monitor-VideoToolkit.ps1`
- Watchdog log: `C:\Users\Admin\Desktop\video_toolkit\storage\temp\video_toolkit_watchdog.log`

## Scheduled tasks created

- `VideoToolkit-AutoStart`: starts the site automatically for the `Admin` Windows user session. A true system-start trigger was attempted but Windows returned `Access denied`; this requires elevated/admin task registration. The working fallback is a scheduled task triggered at user logon.
- `VideoToolkit-Watchdog-7min`: checks `http://127.0.0.1:8001/health` every 7 minutes and starts/restarts the service if needed.

## Commands used

Watchdog task:

```powershell
schtasks /Create /TN "VideoToolkit-Watchdog-7min" /SC MINUTE /MO 7 /RL LIMITED /F /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"C:\Users\Admin\Desktop\video_toolkit\scripts\windows\Monitor-VideoToolkit.ps1\""
```

Auto-start task:

```powershell
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -ExecutionPolicy Bypass -File "C:\Users\Admin\Desktop\video_toolkit\scripts\windows\Start-VideoToolkit.ps1"'
$trigger = New-ScheduledTaskTrigger -AtLogOn -User 'Admin'
$principal = New-ScheduledTaskPrincipal -UserId 'Admin' -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings
Register-ScheduledTask -TaskName 'VideoToolkit-AutoStart' -InputObject $task -Force
```

Attempted true system-start task:

```powershell
New-ScheduledTaskTrigger -AtStartup
Register-ScheduledTask -TaskName 'VideoToolkit-AutoStart' ...
```

Result: `Access denied` from Windows task registration.

## Verification procedure

1. Run `Start-VideoToolkit.ps1` manually.
2. Run `Monitor-VideoToolkit.ps1` manually.
3. Confirm `http://127.0.0.1:8001/health` returns `status = ok`.
4. Confirm `http://127.0.0.1:8001/` returns HTTP 200 and the page title `Unidad de Análisis de Video`.
5. Confirm both scheduled tasks exist and are `Ready`.
6. Confirm the watchdog log contains successful health check entries.
