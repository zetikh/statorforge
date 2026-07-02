@echo off
rem Build the single-file StatorForge.exe (Windows). Result: dist\StatorForge.exe
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"

echo === StatorForge exe build === > build_output.txt
%PY% -m pip install -e . pyinstaller >> build_output.txt 2>&1
%PY% -m PyInstaller --onefile --name StatorForge --paths src ^
  --collect-submodules statorforge app_launcher.py >> build_output.txt 2>&1
echo === finished with exit code %errorlevel% === >> build_output.txt
if exist dist\StatorForge.exe (
  echo SUCCESS: dist\StatorForge.exe >> build_output.txt
) else (
  echo FAILED - see above >> build_output.txt
)
type build_output.txt | more +2
timeout /t 5 >nul
