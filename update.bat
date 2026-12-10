@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
rem Обновляет: код (git pull, если это git-репозиторий), Python-зависимости,
rem сервер CS2 (steamcmd app_update 730) и плагин.
rem CounterStrikeSharp после обновлений CS2 иногда ломается: см. TROUBLESHOOTING.md
set "VPY=%CD%\.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\brain"
where git >nul 2>nul && if exist .git git pull --ff-only
"%VPY%" -m pip install -r requirements.txt
dotnet build server-plugin\PhantomAI.Contracts -c Release || exit /b 1
dotnet build server-plugin\PhantomAI.Plugin -c Release || exit /b 1
if "%~1"=="--css" "%VPY%" -c "from phantom.server.manager import ServerManager;from phantom.util.config import load_config;print(ServerManager(load_config()).install_css())"
"%VPY%" -m phantom.server.manager update
echo Готово. Если CounterStrikeSharp не загружается после обновления CS2: update.bat --css
endlocal
