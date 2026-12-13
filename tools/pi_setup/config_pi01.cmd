@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0burn_sd.ps1" -Number 1 -ConfigOnly
