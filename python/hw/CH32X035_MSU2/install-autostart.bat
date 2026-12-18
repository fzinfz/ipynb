@echo off
rem install-autostart.bat - start noGUI_PCState.py hidden at every logon via uv.
rem
rem Why: the MSU2 mini monitor should keep running after logon with no console
rem window. The task is registered S4U ("Run whether user is logged on or not"
rem + "Do not store password") and Hidden, exactly as noted in noGUI_PCState.py.
rem S4U tasks only reach local resources - fine for the COM port - and need no
rem admin rights and no stored password. uv is launched with --offline so the
rem task never tries to download psutil/pyserial at logon.
rem
rem Undo:  schtasks /delete /tn "MSU2PCState" /f

setlocal
set "TASKNAME=MSU2PCState"
set "PY_SCRIPT=%~dp0noGUI_PCState.py"
set "WORK_DIR=%~dp0"

rem --- locate script and uv before touching Task Scheduler ---
if not exist "%PY_SCRIPT%" (
    echo [FAIL] noGUI_PCState.py not found next to this script.
    pause
    exit /b 1
)

set "UV_EXE="
for /f "delims=" %%P in ('where uv 2^>nul') do if not defined UV_EXE set "UV_EXE=%%~P"
if not defined UV_EXE (
    echo [FAIL] uv not found on PATH. Install it first:
    echo        https://docs.astral.sh/uv/getting-started/installation/
    pause
    exit /b 1
)
echo Using uv: %UV_EXE%

rem --- warm the uv cache (Python + the script's inline deps) ---
rem S4U has no network. Without this the first logon would try to download
rem psutil/pyserial and fail. Same version floors as the PEP 723 header.
echo Caching Python interpreter...
"%UV_EXE%" run python -c "import sys; print(sys.version.split()[0])"
if errorlevel 1 (
    echo [FAIL] uv could not provide a Python interpreter.
    pause
    exit /b 1
)

echo Caching dependencies psutil + pyserial...
"%UV_EXE%" run --with "psutil>=7.2.2" --with "pyserial>=3.5" python -c "import psutil, serial; print('deps cached')"
if errorlevel 1 (
    echo [FAIL] could not cache dependencies - fix network/uv and retry.
    pause
    exit /b 1
)

echo Verifying offline resolution...
"%UV_EXE%" run --offline --with "psutil>=7.2.2" --with "pyserial>=3.5" python -c "import psutil, serial; print('offline ok')"
if errorlevel 1 (
    echo [FAIL] offline run does not work yet - the S4U task would fail at logon.
    pause
    exit /b 1
)

rem --- stop any running instance so the COM port is free ---
rem Match only uv/python running the script, never this PowerShell ($PID):
rem the -match pattern itself is part of our own CommandLine.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me=$PID; Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $me -and $_.Name -match '^(uv|python|pythonw)\.exe$' -and $_.CommandLine -match 'noGUI_PCState' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host ('  stopped PID ' + $_.ProcessId + ' (' + $_.Name + ')') }"

rem --- register the logon task (hidden, S4U, restart on failure) ---
rem RestartCount covers the script's SystemExit(3) on a stuck COM handle and
rem any crash: Task Scheduler brings it back within a minute.
rem ExecutionTimeLimit 0 = never kill the long-running monitor.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $uv=$env:UV_EXE; $py=$env:PY_SCRIPT; $wd=$env:WORK_DIR; $tn=$env:TASKNAME; $arg='run --offline ' + [char]34 + $py + [char]34; $action=New-ScheduledTaskAction -Execute $uv -Argument $arg -WorkingDirectory $wd; $trigger=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType S4U -RunLevel Limited; $settings=New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1); Register-ScheduledTask -TaskName $tn -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null"
if errorlevel 1 (
    echo [FAIL] could not create task "%TASKNAME%"
    pause
    exit /b 1
)

echo [OK] task "%TASKNAME%" registered for noGUI_PCState.py via uv
echo      hidden at every logon - no console, no password stored.

rem --- start it now so no re-login is needed ---
schtasks /run /tn "%TASKNAME%"
if errorlevel 1 echo [WARN] could not start the task now - it runs at next logon.
ping -n 4 127.0.0.1 >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me=$PID; $p=Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $me -and $_.Name -match '^(uv|python|pythonw)\.exe$' -and $_.CommandLine -match 'noGUI_PCState' }; if ($p) { Write-Host ('[OK] noGUI_PCState.py is running (' + @($p).Count + ' processes in the uv -> python tree).'); $p | ForEach-Object { Write-Host ('     PID ' + $_.ProcessId + '  ' + $_.Name) } } else { Write-Host ('[WARN] noGUI_PCState.py is not running yet - check task ' + [char]34 + $env:TASKNAME + [char]34 + ' in Task Scheduler (taskschd.msc).'); exit 1 }"

echo.
echo Undo: schtasks /delete /tn "%TASKNAME%" /f
pause
endlocal
