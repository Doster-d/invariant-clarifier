---
type: api
description: Выбор модуля Python по задаче и переход к сгенерированным сигнатурам.
---

# Интерфейсы Python

При встраивании ядра начните с [руководства Python API](../development/api-reference/index.md).
В нем приведены примеры согласования правила и сохранения сессии. Перед работой с локальным
сервисом проверьте [форматы, редакции и категории ошибок](../development/api-reference/guide.md).

| Задача | Точка входа |
| --- | --- |
| Создать наблюдение, оценить кандидата и согласовать свойство | [ClarificationSession][invariant_clarification.session.aggregate.ClarificationSession] |
| Открыть локальную сессию и управлять подготовкой проверок | [service][invariant_clarification.service] |
| Построить комплект проверок и оценить его готовность | [verification][invariant_clarification.verification] |
| Сформировать тест и выражения CEL для функции | [native_preparation.check_generation][invariant_clarification.native_preparation.check_generation] |

Сайт собирает сигнатуры и описания из исходного кода. Полный каталог находится
в меню **Разработка → Python API → Модули Python**. Наличие модуля в каталоге
помогает читать код. Поддерживаемые точки входа перечислены в руководстве.

Для работы с файлами проекта выполните [сценарий подготовки проверки](../guides/prepare-checks.md).
Операции с рабочей копией требуют доверенного вызывающего кода.
