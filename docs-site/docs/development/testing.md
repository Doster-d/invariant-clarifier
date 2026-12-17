---
type: test-guide
description: Текущие проверки и трассируемый план тестов.
---

# Тестирование

## Текущая проверка

Код разделен на модульные и интеграционные тесты:

```bash
uv run --locked pytest tests/unit
uv run --locked pytest tests/integration
make test
```

`make test` запускает обе группы через coverage.py. Проверка завершается ошибкой, если покрытие
ветвей меньше 90%.

Hypothesis проверяет свойства JSON-нормализации и независимость сериализованных копий. Эти тесты
входят в модульную группу.

## Проверки проекта

- WPS и Ruff: `make lint`.
- Типы: `make typecheck`.
- Полный локальный набор: `make check-local`.
- OpenSpec: `openspec validate --all --strict --no-interactive`.
- Reqstool: `reqstool validate --strict local -p docs/reqstool`.
- Reqstool core: `reqstool validate --strict local -p docs/reqstool/core`.
- Состояние требований: `reqstool status --check-all-reqs-met local -p docs/reqstool`.

Reqstool содержит шесть требований `CORE_0001`–`CORE_0006` и шесть SVC. Текущий статус
реализации и тестов: 6/6 требований выполнены.

Проверка сайта выполняется отдельно от проверок приложения.

## Границы тестов

Модульные тесты проверяют модели, CEL-адаптер, выбор наблюдения и переходы сессии изолированно.
Интеграционные тесты проверяют SQLite, демонстрационный сценарий и установленные данные пакета.

## API-документация

Docstring-и исходного кода являются источником описаний модулей, классов и публичных методов.
Пакет разделен на `domain`, `oracle`, `session` и `persistence`. При сборке сайта генератор
API должен читать эти docstring-и, а ручные страницы описывают только пользовательские сценарии.
