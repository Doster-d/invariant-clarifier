---
type: feature
description: Как ответить на уточняющий вопрос, предложить трактовку и утвердить правило.
---

# Ответы и утверждение правила

Ответьте, допустимо ли показанное поведение программы. Затем отдельно утвердите трактовку, которую
следует использовать при подготовке проверок.

Для ответа нужен открытый `Question` в [сессии](session.md). Если хотите сравнить ветви
демонстрации, для каждой откройте [новую базу](../quickstart/first-run.md#run-demo).

## Состояния решения { #decision-lifecycle }

<figure markdown="span" class="doc-diagram">

![Defer оставляет вопрос открытым. Accept, Reject и Propose закрывают вопрос, а Approve утверждает правило](../assets/diagrams/decision-lifecycle.svg)

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Переходы встроенной демонстрации.</figcaption>

</figure>

Отсрочку сервис добавляет в историю. Утверждение создает новую редакцию свойства. При отклоненной
операции сервис сохраняет прежнее состояние.

Исходник схемы: [Mermaid](../assets/diagrams/decision-lifecycle.mmd).

## Примите или отклоните наблюдение { #accept-or-reject }

1. Сверьте вход, результат и `Verdicts` в `Question`. Решите, допустим ли показанный результат.

2. Выберите действие:

    | Клавиша и кнопка | Когда выбрать | Результат в новой демонстрации |
    | ---------------- | ------------- | ------------------------------ |
    | `a` (**Accept**) | Показанный результат допустим. Сервис исключает кандидатов с `F`. | Для `[1, 3]` остается активным `C2`. |
    | `r` (**Reject**) | Показанный результат недопустим. Сервис исключает кандидатов с `P`. | Для `[1, 3]` остается активным `C1`. |

3. Проверьте статусы в `Candidates`, строку `Question: resolved` и тип ответа в `Decisions`.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/accept-exclude.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/accept-exclude-compact.svg">

![После Accept отключен C1, активен C2 и в истории есть accept](../assets/media/tui/accept-exclude.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Accept: найдите C1 [excluded] и C2 [active] в Candidates.</figcaption>

</figure>

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/reject-keep-copies.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/reject-keep-copies-compact.svg">

![После Reject C1 остается активным, C2 исключен, в истории есть reject](../assets/media/tui/reject-keep-copies.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Reject: в отдельной сессии найдите C1 [active] и C2 [excluded].</figcaption>

</figure>

**Результат:** вопрос закрыт, ответ сохранен. `U`, `NA` и `ERROR` сами по себе не исключают
кандидата. Если действие исключило бы всех активных кандидатов, сервис отклоняет запись. При
неоднозначном выборе проверьте кандидатов перед отдельным [утверждением](#approve).

## Отложите ответ { #defer }

1. Если для решения нужны дополнительные сведения, нажмите `d` (**Defer**).
2. Проверьте, что `Decisions` содержит `defer`. Убедитесь, что в `Question` осталось то же
    наблюдение и статусы кандидатов сохранились.
3. Чтобы продолжить позже, нажмите `q` и [снова откройте ту же базу](session.md#resume-session).
    Когда сведения появятся, примите или отклоните открытое наблюдение.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/defer-reopened.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/defer-reopened-compact.svg">

![После повторного запуска видны вопрос о [1, 3] и ответ defer](../assets/media/tui/defer-reopened.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>После повторного запуска Question не изменился, а в Decisions есть defer.</figcaption>

</figure>

**Результат:** история сохраняет отсрочку. Ответить на вопрос можно после повторного открытия.

## Предложите трактовку { #propose }

1. Если вы изучаете демонстрацию, нажмите `n` (**Propose**) при открытом вопросе. TUI копирует
    первого активного кандидата с новым ID. На свежей сессии появится `C1-proposal-2`.
2. Проверьте `propose` в `Decisions`, новый ID в `Candidates` и `Question: resolved`. При успешной
    записи предложение закрывает вопрос. Оно не подтверждает допустимость показанного результата.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/propose-copy.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/propose-copy-compact.svg">

![Кандидат C1-proposal-2 активен, вопрос закрыт, ответ propose сохранен](../assets/media/tui/propose-copy.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сравните C1 и C1-proposal-2: описание одинаковое, а идентификаторы разные.</figcaption>

</figure>

В TUI нет ввода нового выражения. Чтобы предложить собственную трактовку, интегратор передает
`proposed_candidate` с новым ID и текущей привязкой свойства через `apply_answer` в
[справочнике MCP](../reference/mcp.md). Сервис сверяет кандидата с прежними `accept` и `reject`.
Он может сохранить противоречащего кандидата со статусом `[excluded]`, если остались активные
кандидаты. Утверждать можно только активного кандидата.

## Утвердите правило { #approve }

1. Проверьте `Question: resolved` и запись ответа в `Decisions`. Убедитесь, что правило еще не
    утверждено и нужный кандидат остается активным.
2. Нажмите `p` (**Approve**). Если сессия содержит `propose`, TUI выбирает активного кандидата
    из последнего такого ответа. Без `propose` TUI выбирает единственного активного кандидата.
    Если TUI не смог определить выбор, укажите нужный `candidate_id` через `approve_rule` в
    [справочнике MCP](../reference/mcp.md).
3. Проверьте статус `[selected]` в `Candidates`. Прокрутите до `Artifacts` и найдите
    `approved_rule: committed` и `Approved rule revision:`. История ответов остается в `Decisions`.

Для примера см. [снимок после утверждения](../quickstart/first-run.md#approved-example).

**Результат:** сервис сохранил правило и повысил редакцию свойства. После утверждения уточнять это
свойство в той же сессии нельзя. Утверждение не запускает тесты и не выдает разрешение на реализацию.
Прочитайте, [как проверить готовность к реализации](session.md#readiness).

Если TUI сообщает об отклоненной записи,
[перечитайте состояние](../troubleshooting/common.md#action-not-applied) перед повтором. Полный
список переходов см. в [модели состояния](../architecture/state.md).
