@echo off
rem Generate the fan_100w demo design into examples\fan_100w_output
cd /d "%~dp0"
echo === StatorForge demo run === > demo_output.txt

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"

%PY% -m statorforge.cli design examples\blower_50w.yaml -o examples\blower_50w_output >> demo_output.txt 2>&1
echo === finished with exit code %errorlevel% === >> demo_output.txt
type demo_output.txt
timeout /t 4 >nul
