@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
rem Положите .dem файлы в папку demos\ и запустите train.bat
rem Дополнительные параметры передаются конвейеру, например:
rem   train.bat --epochs 40
rem   train.bat --val-demo <demo_id>
rem Профиль игрока из демок:  train.bat fit-profile --player ropz
if not exist .venv\Scripts\python.exe (echo Сначала запустите install.bat & exit /b 1)
set "VPY=%CD%\.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\brain"
set "AWPY_DATA_DIR=%CD%\data\awpy"
if "%~1"=="fit-profile" (
  "%VPY%" -m phantom.ml.pipeline %*
) else (
  "%VPY%" -m phantom.ml.pipeline run %*
)
echo Отчёт: models\reports\
endlocal
