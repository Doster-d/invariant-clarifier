---
type: troubleshooting
description: Симптомы, диагностика и восстановление для CLI, TUI и состояния сессии.
---

# Диагностика

## Установка и окружение { #installation }

1. Если оболочка не находит `uv`, проверьте, что `uv` установлен и доступен в текущем терминале.
2. Если не удается установить пакет для вашей платформы, определите архитектуру, версию Python
    и тип libc по [системным требованиям](../installation/requirements.md#platform-wheels).
    Для стандартной установки из готовых пакетов на Linux подходит среда с glibc 2.34 или новее.
3. Если команда `invariant-clarifier` недоступна, вернитесь в корень репозитория и выполните
    [установку](../installation/install.md). Используйте вызов через `uv run --locked`.

**Проверка:** справка `invariant-clarifier` выводит подкоманды `tui` и `serve`.

## TUI не открывается { #startup }

1. Проверьте, что команда запущена в интерактивном терминале. Для встроенной демонстрации
    используйте запуск [без `--url`](../quickstart/first-run.md#run-demo).
2. При запуске с `--url` проверьте, что `serve` продолжает работать, а хост, порт и путь `/mcp`
    совпадают с адресом в [справочнике CLI](../reference/cli.md). Ошибка первого подключения
    появляется в терминале до открытия панелей.
3. Если интерфейс открылся, но панели показывают `unavailable`, прочитайте `Error:`. При ошибке
    первоначального открытия или `F5` интерфейс скрывает состояние и отключает действия с сессией.
    Устраните причину и нажмите `F5`.

**Проверка:** `Candidates` показывает трактовки, `Question` – текущий вопрос или
`Question: resolved`.

## Действие не применилось { #action-not-applied }

| Симптом | Что проверить и сделать |
| ------- | ---------------------- |
| `Action not applied. Review the refreshed state before retrying.` | Редакция изменилась после загрузки. TUI уже перечитал состояние, если обновление удалось. Сверьте `Question` и `Decisions`. Повторяйте действие, только если оно применимо к текущему состоянию. |
| `p` ничего не меняет | Проверьте, что `Question: resolved`, в `Decisions` есть ответ и правило еще не утверждено. Пока вопрос открыт, `p` его не закрывает. |
| `Cannot identify a candidate for approval. Use MCP to select a candidate explicitly.` | TUI не смог однозначно определить кандидата. Сверьте активных кандидатов и передайте нужный `candidate_id` через [`approve_rule`](../reference/mcp.md). |
| MCP сообщает `revision_conflict` или диагностику `stale_session` | Выполните `open_project` с той же парой идентификаторов. Перечитайте состояние. Для новой записи возьмите свежую `session_revision` как `expected_revision`. |
| MCP сообщает `project_precondition` | Проверьте, открыт ли проект и совпадает ли пара идентификаторов. Для другой пары запустите отдельный экземпляр сервиса. |

**Проверка:** после успешного ответа нужный тип появляется в `Decisions`. После утверждения
в `Artifacts` появляется `Approved rule revision:`.

## Ошибка хранилища { #storage }

Симптомы: `State database operation failed.` при открытии или записи, `storage_unavailable`
в диагностике MCP или `persistence_conflict`. Они не указывают точную причину сбоя.

1. Сверьте путь `--database` и права чтения и записи файла и его каталога. При `--url` проверьте
    файл на стороне `serve`. Если есть конфликт с хранилищем, проверьте, что другой процесс не
    записал более новую редакцию.
2. Откройте тот же файл после устранения причины. Если данные повреждены, сохраните исходный
    файл и используйте проверенную согласованную резервную копию. Не исправляйте строки SQLite
    вручную.
3. Нажмите `F5` или снова откройте сессию через MCP. Сверьте `Question`, `Decisions` и `Artifacts`
    перед любой новой записью.

Для повторения демонстрации можно указать [новую базу](../quickstart/first-run.md#run-demo).
Она начнет новую демонстрацию без истории старой базы.

## Готовность к реализации заблокирована { #blocked-readiness }

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/readiness-check-failed.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/readiness-check-failed-compact.svg">

![Readiness: blocked после неуспешной проверки check-deduplicate](../assets/media/tui/readiness-check-failed.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сверьте prepared_check_failed в Diagnostics и Approved rule revision: 2.</figcaption>

</figure>

1. Если панель показывает `Readiness: blocked`, прочитайте причины в `Diagnostics`.
2. Если вопрос еще открыт, [ответьте на него](../usage/decisions.md#accept-or-reject).
    Если вопрос закрыт, но правило не утверждено, [утвердите правило](../usage/decisions.md#approve).
3. Если после утверждения `Diagnostics` показывает `Implementation is not authorized yet.`,
    проверьте результаты проверок. Для неудавшейся проверки в диагностике указан ее идентификатор.
    В демонстрации сверьте запись через [MCP](../reference/mcp.md#record-prepared-checks).
    Для целевого проекта проверьте внешний прогон по [руководству](../guides/prepare-checks.md).
    В обоих случаях повторно утверждать правило не нужно.
4. После исправления причины перечитайте состояние через `F5` или `open_project`. Если сценарий
    предусматривает выдачу разрешения, [проверьте готовность и сведения о разрешении](../usage/session.md#readiness).
    В быстром старте после одного утверждения `Readiness: blocked (evidence mode: demo)` остается
    ожидаемым результатом.

## Привязка Git требует проверки { #workspace }

При `workspace_drift`, `workspace_unavailable` или `workspace_reconciliation` проверьте путь
`--project-root` и состояние рабочей копии по [руководству Git](../guides/git-workspace.md).
При `workspace_reconciliation` сначала сверьте незавершенную запись с историей Git. Не создавайте
замещающий коммит и не сбрасывайте чужие изменения.

После восстановления откройте ту же пару «проект – сессия» и перепроверьте `Readiness` и
`Artifacts`. Ранее показанное разрешение на реализацию не подтверждает текущую привязку.
Допустимые переходы описаны в [состояниях сессии](../architecture/state.md).
