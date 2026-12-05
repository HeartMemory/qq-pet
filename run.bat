@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title qq-pet

if not exist ".env" goto NoEnv

where uv >nul 2>nul
if errorlevel 1 goto NoUv

echo [INFO] Syncing dependencies...
uv sync
if errorlevel 1 goto SyncFailed

echo [INFO] Starting qq-pet (Ctrl+C to stop)...
uv run qq-pet

echo.
echo [INFO] qq-pet exited. Log file: logs\qq-pet.log
pause
exit /b 0

:NoEnv
if exist ".env.example" copy /y ".env.example" ".env" >nul
echo [INFO] .env was missing, created from .env.example
echo [INFO] Please edit .env first: PET_WS_TOKEN / PET_UIN / OWNER_UIN
pause
exit /b 1

:NoUv
echo [ERROR] uv is not installed.
echo Install it from: https://docs.astral.sh/uv/getting-started/installation/
pause
exit /b 1

:SyncFailed
echo [ERROR] Failed to install dependencies. Check the message above.
pause
exit /b 1
