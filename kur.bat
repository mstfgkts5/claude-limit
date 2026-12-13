@echo off
cd /d "%~dp0"
echo.
echo  Claude Limit kuruluyor...
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo  Python bulunamadi. https://www.python.org/downloads/ adresinden kurup tekrar deneyin.
  pause
  exit /b 1
)
%PY% --version

if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto hata
)
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto hata

start "" ".venv\Scripts\pythonw.exe" "%~dp0claude_limit.py"
echo.
echo  Kuruldu ve baslatildi. Saatin yanindaki simgeye bakin
echo  (gorunmuyorsa gorev cubugundaki yukari ok isaretinin icinde olabilir).
echo  Ilk acilista Claude hesabiniza giris yapmaniz istenecek.
echo.
pause
exit /b 0

:hata
echo.
echo  Kurulumda hata olustu. Yukaridaki mesaji Claude'a gonderin.
pause
exit /b 1
