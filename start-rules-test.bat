@echo off
rem Starts the test page without AI (Layer 1 rules and the sentence list).
rem Needs Python 3.11 or newer. Close this window to stop the page.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi. Python 3.11 veya daha yenisini python.org adresinden kurun.
  echo Python was not found. Install Python 3.11 or newer from python.org.
  pause
  exit /b 1
)
python -m playground --rules-only
if errorlevel 1 pause
