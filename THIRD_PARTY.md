# Зависимости и лицензии

Собственный код Phantom AI (мозг, плагин `PhantomAI.Plugin`, `PhantomAI.Contracts`,
панель) — MIT. Исключение: `server-plugin/PhantomAI.BotControllerAdapter` — AGPL-3.0-only,
потому что ссылается на AGPL-код CS2-Bot-Controller; он собирается только если вы сами
положили исходники в `server-plugin/third_party/CS2-Bot-Controller`.

| Компонент | Лицензия | Как попадает к вам |
|---|---|---|
| CS2 Dedicated Server (app 730) | Steam Subscriber Agreement | Скачивается SteamCMD анонимно в `server\cs2` |
| SteamCMD | Valve | Скачивается с CDN Valve |
| Metamod:Source | zlib | Скачивается с mms.alliedmods.net |
| CounterStrikeSharp | GPL-3.0 (+ plugin exception) | Скачивается с GitHub Releases |
| CounterStrikeSharp.API (NuGet) | GPL-3.0 (+ plugin exception) | При сборке плагина |
| CS2-Bot-Controller (опционально) | AGPL-3.0 | Вы скачиваете сами |
| demoparser2 | MIT | pip |
| awpy, awpy-data | MIT | pip / `awpy get` |
| numpy, pandas | BSD-3-Clause | pip |
| polars | MIT | pip |
| pyarrow | Apache-2.0 | pip |
| PyTorch | BSD-3-Clause | pip |
| ONNX, ONNX Runtime | Apache-2.0 / MIT | pip |
| FastAPI, Starlette, Pydantic, Uvicorn | MIT / BSD-3-Clause | pip |
| python-multipart, httpx | Apache-2.0 / BSD-3-Clause | pip |
| psutil | BSD-3-Clause | pip |
| pytest | MIT | pip |
| React, Vite, TypeScript | MIT / MIT / Apache-2.0 | npm (только для сборки панели) |

Демки в `demos\` — ваши файлы; профессиональные демки публикуются турнирными
операторами/HLTV, используйте их в личных целях.
