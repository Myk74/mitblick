@echo off
cd /d "%~dp0"
docker info >nul 2>&1
if errorlevel 1 (
  echo Docker laeuft nicht. Bitte starten Sie zuerst Docker Desktop und versuchen Sie es dann erneut.
  pause
  exit /b 1
)
docker compose up -d --build --wait
if errorlevel 1 (
  echo Mitblick konnte nicht gestartet werden. Die Meldung steht oben.
  pause
  exit /b 1
)
start "" http://localhost:8090
