---
type: command
description: Команды и параметры Invariant Clarifier для TUI и локального MCP-сервера.
---

# Командная строка

`invariant-clarifier` запускает терминальный интерфейс (`tui`) или отдельный MCP-сервер (`serve`).
В checkout запускайте команды из корня репозитория через `uv run --locked`.
В установленном окружении вызывайте `invariant-clarifier` напрямую.
Условия установки приведены в [быстром старте](../quickstart/first-run.md).

Чтобы сверить команды и параметры установленной версии, выполните:

```bash
uv run --locked invariant-clarifier --help
uv run --locked invariant-clarifier tui --help
uv run --locked invariant-clarifier serve --help
```

## `tui` { #tui }

```text
invariant-clarifier tui [--database PATH] [--project-root PATH] [--url URL]
```

Без `--url` приложение запускает MCP-сервер в том же процессе, без HTTP. Оно открывает
встроенный сценарий или восстанавливает его из указанной базы. При `--url` приложение
подключается к уже запущенному серверу через Streamable HTTP. Сервер выбирает хранилище;
клиент в этом режиме не использует `--database` и `--project-root`.

| Параметр | По умолчанию | Назначение |
| --- | --- | --- |
| `--database PATH` | `invariant.sqlite3` | Файл SQLite для режима без `--url`. Относительный путь отсчитывается от текущего каталога. |
| `--project-root PATH` | Не задан | Рабочая копия для локальной публикации артефактов в Git. Действует в режиме без `--url`. См. [условия Git-режима](../guides/git-workspace.md). |
| `--url URL` | Не задан | Адрес сервера, например `http://127.0.0.1:8000/mcp`. Применяйте только к доверенному локальному серверу. |

Успешный запуск показывает кандидатов и состояние сессии. Для выхода нажмите `q`.
Порядок действий и ожидаемый результат см. в [руководстве по сессии](../usage/session.md).

## `serve` { #serve }

```text
invariant-clarifier serve [--host HOST] [--port PORT] [--database PATH] [--project-root PATH]
```

Сервер принимает MCP-запросы через Streamable HTTP на `/mcp`. Сервис открывает или создает
сессию при первом успешном `open_project`. Клиенты одного процесса используют одну привязку
проекта и сессии. См. [контракт открытия сессии](mcp.md#tools).

| Параметр | По умолчанию | Назначение |
| --- | --- | --- |
| `--host HOST` | `127.0.0.1` | Адрес прослушивания. Принимает только loopback IPv4 или IPv6. `localhost` преобразуется в `127.0.0.1`. |
| `--port PORT` | `8000` | Целый номер порта прослушивания. |
| `--database PATH` | `invariant.sqlite3` | Файл SQLite. Относительный путь отсчитывается от текущего каталога. |
| `--project-root PATH` | Не задан | Рабочая копия для локальной публикации артефактов в Git. См. [условия Git-режима](../guides/git-workspace.md). |

Успешный запуск сообщает в журнале адрес прослушивания. Для остановки процесса нажмите
`Ctrl+C` в его терминале. Проверьте соединение по
[примеру отдельного MCP-клиента](../integrations/mcp.md#loopback-example).

!!! warning "Доступ к HTTP есть у локальных процессов"
    Сервер не проверяет личность клиента. На машине с недоверенными процессами используйте
    `tui` без `--url`. См. [границы безопасности](../security/overview.md).

## Исследовательский пакет { #experiments }

Исследовательские команды поставляются отдельным пакетом
`invariant-clarification-experiments`. Они не входят в установку приложения.

```bash
uv sync --locked --package invariant-clarification-experiments
uv run --locked --no-dev --package invariant-clarification-experiments ic-experiment --help
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment task validate /path/to/bundle
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment task project /path/to/bundle agent /path/to/output
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment run --bundle /path/to/bundle --database /path/to/session.sqlite3 \
  --mode D --strategy D0
```

Для нового сеанса `--bundle` обязателен. Для восстановления укажите `--session-id` и ту же
базу. Провайдер задаётся через `--llm-provider openai-compatible|omp`; его переменные
окружения закрепляются до запуска. Корневая команда `invariant-clarifier experiment` удалена.

Для `openai-compatible` задайте обязательные `IC_LLM_BASE_URL`, `IC_LLM_API_KEY` и
`IC_LLM_MODEL`. Для `omp` задайте обязательную `IC_OMP_MODEL`; при необходимости закрепите
`IC_OMP_BIN`, `IC_OMP_MAX_TIME` и `IC_OMP_MAX_COST`. Ключи не передавайте в аргументах
команды и не сохраняйте в артефактах сеанса.

## Границы параметров { #limits }

`--project-root` выбирает рабочую копию для публикации. При создании сессии сервис использует
встроенный сценарий, включая запуск с этим параметром. CLI не загружает требования из проекта
и не переключает сессию в режим `native`. Для него используйте
[доверенный Python API](../development/api-reference/index.md#native-api).
