@echo off
rem Uygulamayi konsol penceresiyle calistirir; hata olursa mesaji burada gorursunuz.
cd /d "%~dp0"
".venv\Scripts\python.exe" claude_limit.py
pause
