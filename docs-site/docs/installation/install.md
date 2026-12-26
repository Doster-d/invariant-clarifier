---
type: install
description: Как получить репозиторий, установить зависимости и проверить команду invariant-clarifier.
---

# Установка из исходного кода

Подготовьте окружение для `tui` и `serve`. Команды ниже одинаковы для терминала Linux и PowerShell.

## Перед началом

1. Проверьте [системные требования](requirements.md) для вашей платформы.
2. Установите Git и [uv](https://docs.astral.sh/uv/getting-started/installation/). Нужен доступ
    к репозиторию и источникам зависимостей, если пакеты еще не установлены.

## Установите зависимости { #install-from-source }

1. Если у вас еще нет рабочей копии, получите репозиторий:

    ```bash
    git clone https://github.com/Doster-d/invariant-clarifier.git
    cd invariant-clarifier
    ```

2. Из корня репозитория установите только пакет приложения по `uv.lock`:

    ```bash
    uv sync --locked --no-dev --package invariant-clarification
    ```

3. Проверьте, что команда доступна:

    ```bash
    uv run --locked --no-dev --package invariant-clarification \
      invariant-clarifier --help
    ```

**Результат:** справка перечисляет подкоманды `tui` и `serve`. Чтобы проверить работу приложения,
запустите [встроенную демонстрацию](../quickstart/first-run.md).

Этот способ установки не требует Git-хуков или настройки редактора. Среда для внесения изменений
описана в [руководстве разработчика](../development/getting-started.md). Если установка завершилась
ошибкой, см. [диагностику окружения](../troubleshooting/common.md#installation).
