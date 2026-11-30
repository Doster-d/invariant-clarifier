# Invariant Clarifier

[![Quality gates](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml/badge.svg)](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml)

[Установка](docs/SETUP.md) · [Разработка](CONTRIBUTING.md) ·
[Исследование и документы](docs/README.md)

## Обзор

Проект курсовой работы НИУ ВШЭ: согласование проверяемых требований к изменениям в Python-проектах
и генерация тестовых оракулов при разработке с ИИ-агентами.

Если агент сам выбирает трактовку требования и использует её и в коде, и в тестах, тесты могут
проходить даже при нарушении намерения пользователя. Планируемый инструмент показывает примеры, на
которых расходятся кандидаты оракулов, уточняет ожидание у пользователя и связывает проверки с
версией согласованного требования.

См. [постановку задачи](docs/research/problem.md) и [сведения о курсовой работе](docs/PROJECT.md).

## Состояние проекта

Создан каркас Python-пакета, настроены окружение uv, Git-хуки и проверки качества. Начальный тест
проверяет установку пакета и наличие маркера типизации. Прототип согласования и генерации проверок
ещё не реализован; [протокол исследования](docs/research/experiment-protocol.md) описывает план, а
не результаты.

## Установка

Команды проекта работают в Linux и Windows через Makefile. В Windows используется Git Bash; Make
можно запускать и из PowerShell. Проверки в CI выполняются на Ubuntu 24.04. Нужны Git, Bash, Make и
uv 0.13.1. Python 3.12.12 устанавливается через uv. После клонирования и
[подготовки среды](docs/SETUP.md):

```bash
make install
make check
```

## Документация

- [Карта документации](docs/README.md)
- [Рабочий PPP](docs/ppp/README.md) и [презентация HSE Beamer](docs/presentation/README.md)
- [Установка и VS Code](docs/SETUP.md), [проверки качества](docs/QUALITY_GATES.md)

## Участие в разработке

Ошибки и предложения обсуждаются в [Issues](https://github.com/Doster-d/invariant-clarifier/issues).
Порядок работы с кодом и проверками описан в [CONTRIBUTING.md](CONTRIBUTING.md).

## Лицензия

Собственный код и документация проекта распространяются под [MIT](LICENSE). Условия для исходного
PPP, шаблона ВШЭ и графических материалов описаны в
[уведомлениях о сторонних материалах](THIRD_PARTY_NOTICES.md).
