@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0releases\factorio-media-player-1.0.4-windows\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-1.0.4-windows\factorio-media-player.exe"
    exit /b
)
if exist "%~dp0releases\factorio-media-player-1.0.3-windows\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-1.0.3-windows\factorio-media-player.exe"
    exit /b
)
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "OPENBLAS_NUM_THREADS=2"
"%~dp0.venv\Scripts\python.exe" -m factorio_av.launcher
