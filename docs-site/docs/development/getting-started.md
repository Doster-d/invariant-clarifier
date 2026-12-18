---
type: developer-guide
description: Локальная среда, команды и структура текущего ядра.
---

# Начало разработки

## Рабочее дерево

Рабочее дерево может содержать изменения, которые не относятся к текущей задаче.
Не сбрасывайте и не включайте такие изменения в коммит.

## Основные команды

```bash
make install
make format
make check-local
make spec-check
make docs-check
```

Используйте `make format` перед проверками. Для документации проекта применяйте команды из
`CONTRIBUTING.md` и `docs/SETUP.md`.

Исходный пакет разделен по ответственности:

- `domain/` содержит модели, типы, валидацию и ошибки;
- `oracle/` содержит CEL-адаптер;
- `session/` содержит агрегат, переходы и сериализацию;
- `persistence/` содержит SQLite-адаптер.

Docstring-и публичных объектов остаются источником API-описаний для сайта.

## Запуск тестов

```bash
make test
make check-local
```

`make test` проверяет модульные и интеграционные тесты и требует покрытие ветвей не ниже 90%.

## Запуск сервиса и TUI

Запустите локальный MCP-сервис:

```bash
uv run --locked invariant-clarifier serve --host 127.0.0.1 --port 8000 \
  --database invariant.sqlite3
```

В другом терминале запустите TUI через Streamable HTTP:

```bash
uv run --locked invariant-clarifier tui --url http://127.0.0.1:8000/mcp
```

Для быстрого локального прогона без отдельного процесса используйте:

```bash
uv run --locked invariant-clarifier tui --database invariant.sqlite3
```

TUI показывает кандидатов, наблюдения, вердикты, вопросы, решения, readiness,
артефакты и ошибки API. Клавиши `a`, `r`, `d`, `n` и `p` выполняют accept,
reject, defer, propose и approve.

## Текущая реализация

В пакет входят детерминированная оценка CEL, выбор различающего наблюдения, ответы на вопрос,
утверждение правила и восстановление сессии из SQLite.
