@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0releases\factorio-media-player-0.1.5-local\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-0.1.5-local\factorio-media-player.exe"
    exit /b
)
if exist "%~dp0releases\factorio-media-player-0.1.3-local\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-0.1.3-local\factorio-media-player.exe"
    exit /b
)
if exist "%~dp0releases\factorio-media-player-0.1.2-local\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-0.1.2-local\factorio-media-player.exe"
    exit /b
)
if exist "%~dp0releases\factorio-media-player-0.1.1-local\factorio-media-player.exe" (
    start "" "%~dp0releases\factorio-media-player-0.1.1-local\factorio-media-player.exe"
    exit /b
)
if exist "%~dp0releases\Factouh-0.1.0-local\Factouh.exe" (
    start "" "%~dp0releases\Factouh-0.1.0-local\Factouh.exe"
    exit /b
)
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "OPENBLAS_NUM_THREADS=2"
"%~dp0.venv\Scripts\python.exe" -m factorio_av.launcher
