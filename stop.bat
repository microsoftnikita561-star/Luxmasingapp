@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "VPY=%CD%\.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\brain"
rem сервер CS2 (только процесс, запущенный Phantom: pid в runtime\cs2.pid)
"%VPY%" -m phantom.server.manager stop
rem мозг
"%VPY%" -c "import psutil,os,sys;[p.terminate() for p in psutil.process_iter(['cmdline']) if p.info['cmdline'] and 'phantom.server.app' in ' '.join(p.info['cmdline']) and p.pid!=os.getpid()]"
echo Остановлено.
endlocal
