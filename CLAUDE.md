# CLAUDE.md — правила разработки Phantom AI

## Принципы (не нарушать)
- Fair play: код в `brain/phantom/decision`, `humanize`, `memory` получает только `Observation`.
  Никогда не передавайте туда `WorldState`/`PlayerState` врагов. Новый источник
  информации для бота — только через `perception/observation.py` с обоснованием, что
  игрок на месте бота это знал бы.
- Не изменять урон, HP, скорость, точность оружия. Сложность = качество решений и моторики.
- Боты всегда остаются ботами; не переименовывать ботов в настоящих игроков.
- Не придумывать координаты: только nav mesh (awpy-data / экспорт из игры) и демки.
- Не приписывать про-игрокам характеристики: `template` профили нейтральны; `demo_derived`
  создаёт только `phantom.ml.profile_fit` с `evidence` (демки, объём выборки, что не подогнано).
- Не придумывать API CounterStrikeSharp: проверять по сборке NuGet (рефлексией) или исходникам.
- Не выдавать результаты тестового стенда (`sim/`) за игровые; не писать «проверено», если не запускалось.
- Никаких фиктивных данных в панели.

## Структура
- `brain/phantom/` — Python-мозг (см. ARCHITECTURE.md), запуск `python -m phantom.server.app`
- `server-plugin/` — C# плагин CounterStrikeSharp (net10.0)
- `dashboard/` — React + TypeScript + Vite
- `maps/<map>/` — `config.json`, `nav.json`, `stats.json` (из демок)
- `profiles/*.json`, `scenarios/*.json`, `config/phantom.json`
- `models/pretrained/<map>/` — модели в репозитории; обученные пользователем — `models/<версия>/` (не в git)

## Команды
```
cd brain && python -m pytest -q tests            # все тесты (~1 мин)
python -m phantom.tools.benchmark --rounds 100 [--prior] [--holdout <demo_id>]
python -m phantom.ml.pipeline run|status|compare|fit-profile
python -m phantom.sim.fake_plugin --seconds 60    # эмулятор плагина против запущенного мозга
python -m phantom.tools.calibrate --map de_mirage  # калибровка реакции по TTFS из демок
python -m phantom.tools.blind_test export --humans <demo_id> --bots <recording.jsonl|sim>
dotnet build server-plugin/PhantomAI.Plugin -c Release
cd dashboard && npm run build
```
Для запуска из корня репозитория: `PYTHONPATH=brain`.

## Процесс
- После каждого этапа: сборка, тесты, исправление, замер производительности, обновление PROGRESS.md
  (сделано / проверено / осталось / известные проблемы / следующий шаг).
- Личные данные (steamid игроков из MM/FACEIT демок) не коммитить; отчёты обезличивать.
