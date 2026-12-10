@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Сначала запустите install.bat & exit /b 1)
set "VPY=%CD%\.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\brain"
set "AWPY_DATA_DIR=%CD%\data\awpy"
if not exist logs mkdir logs
if not exist runtime mkdir runtime

rem 1) мозг (мост к плагину 127.0.0.1:27555 + API/панель 127.0.0.1:8765)
start "Phantom AI brain" /min "%VPY%" -m phantom.server.app
rem ждём API
for /l %%i in (1,1,30) do (
  "%VPY%" -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/api/status',timeout=1)" >nul 2>nul && goto :api_up
  timeout /t 1 /nobreak >nul
)
echo [ошибка] мозг не запустился, см. logs\brain.log
exit /b 1
:api_up

rem 2) выделенный сервер CS2 (карта по умолчанию из config\phantom.json)
"%VPY%" -c "import urllib.request;print(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8765/api/server/start',method='POST'),timeout=30).read().decode()[:200])"

rem 3) панель
start "" http://127.0.0.1:8765/
echo.
echo Панель: http://127.0.0.1:8765/
echo В игре: откройте консоль (~) и введите   connect 127.0.0.1:27015
echo Команды в чате: !ph next  /  !ph stop  /  !ph mode duels
echo Остановка: stop.bat
endlocal
