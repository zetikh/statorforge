@echo off
rem StatorForge test runner - locates Python robustly, installs deps, runs tests.
cd /d "%~dp0"
echo === StatorForge test run === > test_output.txt

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"

if not defined PY (
  echo ERROR: could not find python.exe >> test_output.txt
  type test_output.txt
  timeout /t 5 >nul
  exit /b 1
)

echo Using interpreter: %PY% >> test_output.txt
echo --- python version --- >> test_output.txt
%PY% --version >> test_output.txt 2>&1

echo --- upgrading pip --- >> test_output.txt
%PY% -m pip install --upgrade pip >> test_output.txt 2>&1

echo --- installing package + deps (first run takes a few minutes) --- >> test_output.txt
%PY% -m pip install -e ".[dev]" >> test_output.txt 2>&1

echo --- pytest --- >> test_output.txt
%PY% -m pytest -v --tb=short >> test_output.txt 2>&1

echo === finished with exit code %errorlevel% === >> test_output.txt
type test_output.txt
echo.
echo Done. Results saved to test_output.txt
timeout /t 4 >nul
