@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo  Phantom AI - установка
echo  Всё ставится в эту папку. Установленная игра CS2 не трогается.
echo ============================================================

rem ---- 1. Python -------------------------------------------------------------
set "PY="
where py >nul 2>nul && (py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12")
if not defined PY where py >nul 2>nul && (py -3.11 -c "import sys" >nul 2>nul && set "PY=py -3.11")
if not defined PY where py >nul 2>nul && (py -3.13 -c "import sys" >nul 2>nul && set "PY=py -3.13")
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo [ошибка] Python 3.11-3.13 не найден. Установите: winget install Python.Python.3.12
  exit /b 1
)
echo [1/6] Python: %PY%
if not exist .venv\Scripts\python.exe (
  %PY% -m venv .venv || (echo [ошибка] не удалось создать .venv & exit /b 1)
)
set "VPY=%CD%\.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\brain"
"%VPY%" -m pip install --upgrade pip >nul

rem ---- 2. PyTorch (CUDA если есть NVIDIA, иначе CPU) ---------------------------
echo [2/6] PyTorch...
where nvidia-smi >nul 2>nul
if %ERRORLEVEL%==0 (
  "%VPY%" -m pip install torch --index-url https://download.pytorch.org/whl/cu128 || "%VPY%" -m pip install torch
) else (
  "%VPY%" -m pip install torch
)
echo [3/6] Python-зависимости...
"%VPY%" -m pip install -r requirements.txt || (echo [ошибка] pip install & exit /b 1)
"%VPY%" -c "import torch;print('  CUDA для обучения:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

rem ---- 3. Геометрия карт awpy (для анализа реакции в демках; необязательно) -----
echo [4/6] Данные карт awpy (версия из config\phantom.json)...
set "AWPY_DATA_DIR=%CD%\data\awpy"
set "AWPYVER=2000952"
for /f "usebackq delims=" %%v in (`call "%VPY%" -c "import json;print(json.load(open('config/phantom.json',encoding='utf-8')).get('awpy_data_version','2000952'))"`) do set "AWPYVER=%%v"
"%VPY%" -m awpy get %AWPYVER% || echo   [предупреждение] не скачалось: время реакции из демок не будет считаться, остальное работает.

rem ---- 4. Плагин CS2 (.NET 10 SDK) -----------------------------------------------
echo [5/6] Сборка плагина сервера...
where dotnet >nul 2>nul
if %ERRORLEVEL% neq 0 (
  echo [ошибка] .NET SDK 10 не найден. Установите: winget install Microsoft.DotNet.SDK.10  и запустите install.bat снова.
  exit /b 1
)
dotnet build server-plugin\PhantomAI.Contracts -c Release || exit /b 1
dotnet build server-plugin\PhantomAI.Plugin -c Release || exit /b 1
if exist server-plugin\third_party\CS2-Bot-Controller\csharp\BotControllerApi (
  echo   найден CS2-Bot-Controller: собираю адаптер ^(AGPL-3.0^)
  dotnet build server-plugin\PhantomAI.BotControllerAdapter -c Release
)

rem ---- 5. Панель управления -----------------------------------------------------
if not exist dashboard\dist\index.html (
  where npm >nul 2>nul && (pushd dashboard & call npm ci & call npm run build & popd) || echo   [предупреждение] Node.js не найден, панель не собрана: winget install OpenJS.NodeJS.LTS
)

rem ---- 6. Сервер CS2 + Metamod + CounterStrikeSharp + плагин ----------------------
echo [6/6] Выделенный сервер CS2 (~35 ГБ при первой установке, в папку server\)...
"%VPY%" -m phantom.server.manager install || (echo [ошибка] установка сервера, см. TROUBLESHOOTING.md & exit /b 1)

echo.
echo Готово. Запуск: start.bat
endlocal
