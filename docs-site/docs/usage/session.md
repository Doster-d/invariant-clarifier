---
type: feature
description: Как открыть сессию, перечитать сохраненное состояние и проверить готовность.
---

# Открытие и чтение сессии

Откройте сессию, чтобы увидеть спорное наблюдение или продолжить работу после выхода. Для TUI
нужны [установленное окружение](../installation/install.md) и интерактивный терминал.

## Выберите способ подключения { #choose-connection }

1. Для новой локальной демонстрации выполните [первый запуск](../quickstart/first-run.md#run-demo).
    Для продолжения укажите прежний `--database`. Без `--url` TUI открывает локальный сервис в том
    же процессе. Отдельный HTTP-сервер не нужен.
2. Если сессия хранится на запущенном локальном сервере, укажите его MCP-адрес через `--url`.
    Параметры `--database` и `--project-root` задайте при запуске `serve`. TUI с `--url` не выбирает
    файл базы на сервере. См. [параметры CLI](../reference/cli.md) и
    [границы безопасности](../security/overview.md).
3. После открытия проверьте, что панель `Question` показывает ожидаемый вопрос или
    `Question: resolved`. Если состояние недоступно, см.
    [диагностику запуска](../troubleshooting/common.md#startup).

**Результат:** при отсутствии сохраненной сессии сервис создает встроенный сценарий. При наличии
состояния он открывает последнюю сохраненную редакцию. Стандартная пара идентификаторов –
`kt-02-control-scenario` и `kt-02-demo`.

TUI не предлагает выбрать другой проект или сессию. Экземпляр сервиса связывается с одной парой
при первом успешном открытии. Интегратору для другой пары нужен отдельный экземпляр сервиса и
[`open_project`](../reference/mcp.md) с нужными идентификаторами. `--project-root` включает привязку
к рабочей копии Git. Этот параметр не загружает ее требования и не включает режим `native`.

## Прочитайте экран { #read-session }

1. В `Candidates` найдите трактовки и статусы: `[active]`, `[excluded]` или `[selected]`.
2. В `Observations` сравните входы и результаты. Строки `Verdicts` показывают оценку каждого
    кандидата на соответствующем наблюдении. Значения приведены в
    [терминологии](../introduction/glossary.md#verdicts).
3. В `Question` найдите наблюдение, по которому требуется ответ. Для открытого вопроса выберите
    [действие](decisions.md). `Question: resolved` означает, что текущего вопроса нет.
4. Прокрутите область вывода до `Decisions`, `Readiness` и `Artifacts`, чтобы проверить сохраненный
    ответ, готовность и сведения об утвержденном правиле.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/question-verdicts.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/question-verdicts-compact.svg">

![В Question показан результат [1, 3] с вердиктами C1=F и C2=P, в Decisions пока none](../assets/media/tui/question-verdicts.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>В Question найдите C1=F и C2=P, прежде чем выбрать Accept или Reject.</figcaption>

</figure>

## Вернитесь к сессии { #resume-session }

<figure markdown="span" class="doc-diagram">

![Запуск открывает новую или прежнюю сессию; F5 перечитывает базу, q закрывает TUI, а запуск с прежней базой восстанавливает состояние](../assets/diagrams/session-lifecycle.svg)

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Перечитайте базу через F5 или снова запустите TUI после выхода.</figcaption>

</figure>

Исходник схемы: [Mermaid](../assets/diagrams/session-lifecycle.mmd).

1. Если TUI открыт, нажмите `F5` (**Refresh**). Интерфейс повторно открывает ту же пару и загружает
    сохраненное состояние. Нажмите `F5`, например, после записи другим клиентом MCP.
2. Если вы вышли через `q`, повторите запуск с тем же файлом `--database`, а для Git-режима – с той
    же рабочей копией. При `--url` подключитесь к серверу с прежней базой и привязкой.
3. Сверьте `Question` и `Decisions` с состоянием перед выходом. Если правило утверждено, проверьте
    `Approved rule revision:` в `Artifacts`.

**Результат:** отложенный вопрос остается открытым. Принятый или отклоненный вопрос остается
закрытым. Повторное открытие само по себе не записывает ответ или утверждение.

## История и редакции { #history-and-revisions }

`Decisions` показывает типы ответов по порядку, например `Decisions: defer, accept`. Утверждение
показано отдельно в `Artifacts`. Для источника, основания и идентификатора вопроса смотрите записи
`decisions` в [ответе MCP](../reference/mcp.md). TUI не открывает произвольную историческую
редакцию.

| Где смотреть | Что означает номер |
| ------------ | ------------------ |
| `session_revision` в MCP | Редакция состояния сессии. При записи передайте ее в `expected_revision`. Даже `defer` записывает решение и увеличивает редакцию сессии. |
| `Approved rule revision:` в TUI или `property_spec.revision` в MCP после утверждения | Редакция свойства. Она увеличивается при утверждении правила. |
| `artifact revision` в `Artifacts` | Редакция указанной записи артефакта. |
| `Authorization revision:` в `Artifacts` | Редакция комплекта проверок, к которому привязано разрешение на реализацию. Строка появляется только при наличии разрешения. |

Коммит Git фиксирует публикацию артефактов в рабочей копии. Он не заменяет редакцию сессии или
редакцию свойства. Допустимые переходы описаны в [модели состояния](../architecture/state.md).

## Проверьте готовность к реализации { #readiness }

<figure markdown="span" class="doc-diagram">

![Готовность блокируют открытый вопрос, отсутствие утвержденного правила или другие причины из Diagnostics](../assets/diagrams/readiness-decision.svg)

<!-- rumdl-disable-next-line MD033 -->
<figcaption>После утверждения правила сверьте результаты проверок и привязку.</figcaption>

</figure>

Исходник схемы: [Mermaid](../assets/diagrams/readiness-decision.mmd).

1. Прочитайте `Readiness`. Если отображается `Readiness: blocked`, найдите причину в `Diagnostics`.
    См. [диагностику готовности](../troubleshooting/common.md#blocked-readiness).

2. В `Artifacts` найдите `Approved rule revision:`, чтобы подтвердить утверждение правила.

3. Чтобы проверить, выдано ли разрешение на реализацию, найдите `Readiness: ready` и строку
    `Implementation authorization: authorized` в `Artifacts`. Сверьте `evidence mode` с задачей:

    - `demo` – демонстрационное разрешение опирается на заявленные результаты проверок встроенного
      сценария. Запись через MCP сама не запускает pytest.
    - `native` – сервис работает с файлами и свидетельством внешнего прогона для целевого проекта.
      Подготовка доступна через [доверенный Python API](../guides/prepare-checks.md).

В примере ниже успешный демонстрационный результат записан через `record_prepared_checks`.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/readiness-authorized.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/readiness-authorized-compact.svg">

![Readiness: ready и номер редакции разрешения](../assets/media/tui/readiness-authorized.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сверьте Readiness: ready и Implementation authorization: authorized.</figcaption>

</figure>

**Результат:** вы можете различить утвержденное правило, блокировку готовности и разрешение на реализацию.
После одного только утверждения встроенного правила ожидается `Readiness: blocked`.
