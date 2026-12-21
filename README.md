# Invariant Clarifier

[![Quality gates](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml/badge.svg)](https://github.com/Doster-d/invariant-clarifier/actions/workflows/quality.yml)

[Установка](docs/SETUP.md) · [Разработка](CONTRIBUTING.md) ·
[Исследование и документы](docs/README.md)

## Обзор

ИИ-агент может неверно понять требование и написать тест под ту же ошибку.
Тогда успешный тест не покажет расхождение с требованием.
Invariant Clarifier должен помочь разработчику уточнить спорное поведение до реализации
и проследить, на каком решении основана каждая проверка.

Это курсовой проект НИУ ВШЭ о функциональных требованиях к изменениям в Python-проектах.

## Состояние проекта

Реализованы детерминированное ядро уточнения, локальный сервис с SQLite,
демонстрационные MCP API и TUI. Доверенный Python API поддерживает подготовку
проверок CEL и pytest для файлов проекта и выдачу G2 после локального коммита.
См. [текущие возможности и целевую архитектуру](docs-site/docs/architecture/overview.md).

## Установка

Команды проекта работают в Linux и Windows через Makefile. В Windows используется Git Bash; Make
можно запускать и из PowerShell. Проверки в CI выполняются на Ubuntu 24.04. Нужны Git, Bash, Make и
uv 0.13.1. Python 3.12.12 устанавливается через uv. После клонирования и
[подготовки среды](docs/SETUP.md):

```bash
make install
make test
make check
```

## Документация

- [Карта документации](docs/README.md)
- [Краткий PPP](docs/ppp/README.md) – исходная краткая заявка в LaTeX с рабочим названием
- [Техническое задание (SRS)](docs/tz/README.md) – требования к комплексу и критерии приемки
- [Итоговый отчет по курсовому проекту (EPP)](docs/epp/README.md)
- [Презентация по подписанному PPP](docs/presentation/README.md)
- [Индивидуальный план проекта](docs/plan/README.md) – этапы и критерии готовности
- [Установка и VS Code](docs/SETUP.md), [проверки качества](docs/QUALITY_GATES.md)

## Участие в разработке

Ошибки и предложения обсуждаются в [Issues](https://github.com/Doster-d/invariant-clarifier/issues).
Порядок работы с кодом и проверками описан в [CONTRIBUTING.md](CONTRIBUTING.md).

## Лицензия

Собственный код и документация проекта распространяются под [MIT](LICENSE). Условия для шаблона ВШЭ
и графических материалов описаны в
[уведомлениях о сторонних материалах](THIRD_PARTY_NOTICES.md).
