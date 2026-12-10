# Решение проблем

Первое, что нужно открыть — панель → **Диагностика**: там проверки Python-пакетов, CUDA,
данных карт, установки сервера, Metamod/CSS/плагина, подключения плагина и результаты
`phantom_probe`. Журналы: `logs\brain.log`, `logs\cs2_server.log`, `logs\training.log`.

## Установка

| Симптом | Решение |
|---|---|
| `Python 3.11-3.13 не найден` | `winget install Python.Python.3.12`, новый терминал, снова `install.bat` |
| `.NET SDK 10 не найден` | `winget install Microsoft.DotNet.SDK.10` (CounterStrikeSharp 1.0.381 собран под net10.0) |
| `CUDA для обучения: False` при наличии NVIDIA | Обновите драйвер; переустановите torch: `.venv\Scripts\python -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128` |
| SteamCMD долго качает / обрывается | Это ~35 ГБ. Повторите `install.bat` — `app_update` продолжит. Проверка файлов: `.venv\Scripts\python -m phantom.server.manager update` |
| `awpy get` не скачался | Не критично: не будет считаться TTFS из демок. Повторите позже или укажите другую версию в `config\phantom.json` (`awpy_data_version`) |
| Панель не открывается, «dashboard not built» | Установите Node.js LTS, затем `cd dashboard && npm ci && npm run build` |

## Сервер и плагин

| Симптом | Решение |
|---|---|
| В консоли сервера нет `[Phantom]`, `meta list` не показывает CSS | Проверьте `server\cs2\game\csgo\gameinfo.gi`: должна быть строка `Game csgo/addons/metamod` (установщик добавляет её и делает копию `.gi.phantom_backup`). **После обновления CS2 файл перезаписывается** — снова запустите `update.bat` |
| CounterStrikeSharp не грузится после обновления CS2 | Valve сменили сигнатуры. Дождитесь новой версии CSS и выполните `update.bat --css` |
| «plugin is not connected» в панели | Мозг должен быть запущен раньше сервера (start.bat так и делает). Плагин переподключается сам; проверьте, что порт 27555 не занят (`config\phantom.json` → `bridge_port`, тот же порт в `server\cs2\game\csgo\addons\counterstrikesharp\configs\plugins\PhantomAI\PhantomAI.json`) |
| Боты стоят/не стреляют | Выполните в консоли сервера `phantom_probe`. Если `fields_drive_movement=false` и нет бэкенда — установите CS2-Bot-Controller и соберите адаптер (см. ниже). Ручной выбор драйвера: `phantom_driver backend|fields|kinematic` |
| Боты «дёргаются» по углам | Родной ИИ перезаписывает углы (`angles_persist_with_native_ai=false` в probe) — нужен драйвер `backend` |
| Не удаётся подключиться из игры | `connect 127.0.0.1:27015`; сервер запущен с `+sv_lan 1`. Брандмауэр Windows может спросить разрешение для cs2.exe |

### Бэкенд CS2-Bot-Controller (лучшее управление)

1. Скачайте исходники CS2-Bot-Controller (AGPL-3.0) в `server-plugin\third_party\CS2-Bot-Controller`
   и установите его сам плагин по инструкции автора.
2. `install.bat` (или `dotnet build server-plugin\PhantomAI.BotControllerAdapter -c Release`, затем
   `.venv\Scripts\python -m phantom.server.manager install-plugin`).
3. `phantom_probe` → `recommended_driver: backend`.

## Обучение

| Симптом | Решение |
|---|---|
| `need at least 2 different matches` | Нужны минимум 2 разных матча на одной карте |
| Нет `stats.json` для карты | Карта есть в nav, но демок по ней не было — популярность позиций равномерная |
| Новая модель хуже старой | Реестр делает активной только версию с лучшим NLL на валидации; сравнить: `.venv\Scripts\python -m phantom.ml.pipeline compare --map de_mirage` |
| Обучение прервалось | Запустите снова: продолжит с `models\<версия>\*_last.pt` (флаг `--no-resume` — с нуля) |

## Восприятие (калибровка оценок)

Дальности слышимости и радиус дыма — оценки (ARCHITECTURE.md). Если боты «слышат»
слишком далеко/близко — правьте `PerceptionConfig` в `brain/phantom/perception/observation.py`.
Для шагов и большинства звуков плагин передаёт настоящий радиус из `EventPlayerSound`,
он имеет приоритет.
