@echo off
title Fernhaven Wealth company assistant
cd /d "%~dp0"
.venv\Scripts\python.exe -m app.start
if errorlevel 1 (
  echo.
  echo The assistant could not start. Please send the text above to the person who looks after it.
  pause
)
