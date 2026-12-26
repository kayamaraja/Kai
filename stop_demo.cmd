@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\web_demo.ps1" -Stop
if errorlevel 1 pause
