# Исследование открытых проектов

Проверено вручную (клонирование, чтение кода и лицензий). Дата: декабрь 2026.

| Проект | Лицензия | Что это | Как используется |
|---|---|---|---|
| [roflmuffin/CounterStrikeSharp](https://github.com/roflmuffin/CounterStrikeSharp) | GPL-3.0 (с исключением для плагинов, допускающим MIT) | .NET-плагины для CS2 через Metamod | Основа плагина. NuGet `CounterStrikeSharp.API` 1.0.381 (net10.0). Все используемые API проверены рефлексией по сборке: `Trace.TraceEndShape`, `TraceOptions`/`Contents`, `CCSNavArea`, `CCSBot` поля, `CCSGameRules`, `CPlantedC4`, `CSmokeGrenadeProjectile`, `EventPlayerSound.Radius` |
| [alliedmodders/metamod-source](https://github.com/alliedmodders/metamod-source) | zlib | Загрузчик плагинов Source 2 | Устанавливается в `server\` (сборка с mms.alliedmods.net) |
| [XBribo/cs2-demotracer](https://github.com/XBribo/cs2-demotracer) | AGPL-3.0 | Воспроизведение траекторий из демок ботами | Не используется напрямую: нативный контроллер только под Windows, AGPL. Идея «реплей → автономия» реализована своим кодом |
| XBribo/CS2-Bot-Controller | AGPL-3.0 | Нативное управление ботами через usercmd (Win+Linux), capability `botcontroller:api` | Опционально: отдельный адаптер `PhantomAI.BotControllerAdapter` (AGPL-3.0). Основной плагин (MIT) от него не зависит |
| [lengran/OpenPrefirePrac](https://github.com/lengran/OpenPrefirePrac) | MIT | Префайр-тренировка со статичными ботами | Изучен как пример режима; код не копировался (последние изменения — февраль 2025) |
| [B3none/cs2-retakes](https://github.com/B3none/cs2-retakes) | GPL-3.0 | Ретейки | Изучен как пример логики ретейков; код не копировался |
| [JamesIde/cs2-retake-executes](https://github.com/JamesIde/cs2-retake-executes) | MIT | Ретейки с выполнением гранат | Изучен |
| [LaihoE/demoparser](https://github.com/LaihoE/demoparser) | MIT | Парсер демок CS2 (Rust + Python `demoparser2`) | Используется (0.42.2) для извлечения тиков и событий |
| [pnxenopoulos/awpy](https://github.com/pnxenopoulos/awpy) | MIT | Анализ демок, nav mesh, callouts, видимость по геометрии | Используется (3.6.0): импорт nav mesh/мест, `VisibilityChecker` для TTFS |
| awpy-data (релиз 2000952, CS2 1.42.0.1) | MIT | Данные карт, извлечённые из игры | Источник `maps/*/nav.json` |
| awpy-fixtures | MIT | Тестовые демки | 3 демки Mirage для обучения/валидации |
| Team-CHT/LibTCS | — | — | Репозиторий не найден (404 на GitHub и в поиске) |
| CSKnow / MLMove (Durst et al.) | MIT | Трансформер движения ботов CS:GO + скриптовый прицел | Изучено: подход «учить тактическое движение, прицел — моделью» совпадает с нашим |
| Pearce & Zhu, «Counter-Strike Deathmatch with Large-Scale Behavioural Cloning» | некоммерческая | BC по пикселям | Не используется (лицензия, другой подход — по экрану) |
| FUNPLAY Ray-Trace | архив | Трассировки для CSS | Не нужен: в CSS появился `Trace.TraceEndShape` |

## Выводы

1. Чистый CSS: телепорт работает, но родной ИИ бота перезаписывает углы
   (`CCSBot::Upkeep`), а надёжность записи кнопок зависит от версии → встроенный тест
   `phantom_probe` + три драйвера (см. ARCHITECTURE.md).
2. GOTV-демки не содержат `round_start/round_end/footstep` → раунды и шаги
   восстанавливаются из тиков; скорость пересчитывается из позиций.
3. Нет открытого датасета «реакция про-игроков» → измеряем время до первого выстрела
   по демкам с проверкой видимости по реальной геометрии.
