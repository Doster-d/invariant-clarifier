# Invariant Clarifier

[![Quality gates](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml/badge.svg)](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml)

[Установка](docs/SETUP.md) · [Разработка](CONTRIBUTING.md) ·
[Проверки качества](docs/QUALITY_GATES.md) · [Презентация](docs/presentation/README.md)

## Обзор

Проект программного средства для согласования инвариантов с разработчиком и генерации тестов с
привязкой к требованиям при разработке ПО с ИИ-агентами.

Цель — разрешать неоднозначности требований до генерации тестов. Планируемый процесс включает выбор
трактовок на конкретных примерах, подготовку плана испытаний и генерацию проверок. Каждый тест
должен быть связан с требованием и его версией.

Проект создаётся как курсовая работа НИУ ВШЭ. [Тема, автор и исходные материалы](docs/PROJECT.md).

## Состояние проекта

Создан каркас Python-пакета, настроены окружение uv, Git-хуки и проверки качества. Прикладная логика
пока не реализована. Начальный тест проверяет установку пакета и наличие маркера типизации.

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

- [Установка и VS Code](docs/SETUP.md)
- [Участие в разработке](CONTRIBUTING.md)
- [Проверки качества](docs/QUALITY_GATES.md)
- [Курсовой проект и PPP](docs/PROJECT.md)
- [Презентация HSE Beamer](docs/presentation/README.md)

## Участие в разработке

Ошибки и предложения обсуждаются в [Issues](https://github.com/Doster-d/invariant-clarifier/issues).
Порядок работы с кодом и проверками описан в [CONTRIBUTING.md](CONTRIBUTING.md).

## Лицензия

Собственный код и документация проекта распространяются под [MIT](LICENSE). Условия для исходного
PPP, шаблона ВШЭ и графических материалов описаны в
[уведомлениях о сторонних материалах](THIRD_PARTY_NOTICES.md).
