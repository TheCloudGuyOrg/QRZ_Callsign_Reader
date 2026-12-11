@echo off
rem Run CallSign Reader with the project virtual environment.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The virtual environment ^(.venv^) was not found. 1>&2
  echo Follow the setup steps in README.md to create it, then run this again. 1>&2
  exit /b 1
)
if not exist "config.toml" (
  echo config.toml was not found. 1>&2
  echo Copy config.example.toml to config.toml and edit it, then run this again. 1>&2
  exit /b 1
)
".venv\Scripts\python.exe" -m callsign_reader %*
exit /b %ERRORLEVEL%
