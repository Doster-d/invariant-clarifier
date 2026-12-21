---
type: api
description: Инструменты MCP, форматы ответов, редакции и причины отказа.
---

# Справочник MCP

MCP предоставляет операции с одной сессией локального сервиса. Для запуска сервера и проверки
подключения используйте [интеграцию MCP](../integrations/mcp.md#loopback-example).
Этот справочник описывает данные вызовов. Схемы входа публикует сервер в `tools/list`.
Модели Python доступны в [сгенерированном справочнике](python.md).

## Инструменты { #tools }

| Инструмент | Обязательные аргументы | Дополнительные аргументы и действие | Результат |
| --- | --- | --- | --- |
| `open_project` | Нет | `project_id`, `session_id`. Читает сохраненную сессию или создает встроенный сценарий. | `StateResponse` |
| `get_state` | Нет | Перепроверяет привязку текущего состояния. | `StateResponse` |
| `apply_answer` | `answer`, `expected_revision` | `question_id` по умолчанию указывает на открытый вопрос. `source` по умолчанию `user`, `basis` по умолчанию `selected observation`. Требования к `proposed_candidate` приведены ниже. | `StateResponse` |
| `approve_rule` | `candidate_id`, `expected_revision`, `scope`, `source`, `basis` | `question_id` по умолчанию берется из последнего решения. Утверждает явный выбор кандидата для закрытого вопроса. | `StateResponse` |
| `record_prepared_checks` | `checks`, `change_id`, `basis_id`, `expected_revision` | Записывает [демонстрационные результаты](#record-prepared-checks). | `StateResponse` |
| `check_readiness` | Нет | Перепроверяет привязку и сообщает готовность к реализации и причины блокировки. | `ReadinessResponse` |

Первый успешный `open_project` связывает экземпляр сервиса с парой проекта и сессии для всех его
клиентов. Без аргументов вызов открывает `kt-02-control-scenario` / `kt-02-demo`. Для другого
`project_id` без `session_id` сервис формирует ID вида `{project_id}-duplicate-removal`. Для
повторного открытия передайте исходную пару. Для другой пары запустите отдельный экземпляр сервиса.

В `apply_answer` допустимы `accept`, `reject`, `defer`, `propose`. Для `propose` передайте
`proposed_candidate` с новым ID и привязкой к текущему свойству. Статус предложения должен быть
`active`. Если поле `status` отсутствует, сервис сам подставляет `active`. Для остальных ответов
опустите `proposed_candidate`. Действия описаны в [руководстве по решениям](../usage/decisions.md).

В решениях и утверждении сервис сохраняет `source` как `mcp:unverified:<source>`, а `basis` – как
указанное клиентом основание. Источник обозначает заявление клиента. MCP не подтверждает личность
человека или происхождение ответа. См. [границы безопасности](../security/overview.md).

## Демонстрационные результаты проверок { #record-prepared-checks }

`record_prepared_checks` сохраняет заявленные результаты для режима `demo`. Инструмент не запускает
pytest и не принимает квитанции подготовки файлов проекта.

1. Получите текущее состояние утвержденного правила. Возьмите `scope`, `requirement_id`,
    `revision` и `svc_ids` из `verification_set.requirement_revision`. В `svc_ids` перечислены
    идентификаторы сценариев проверки требования (SVC).
2. Передайте `checks` как непустой список. В каждой записи укажите `check_id`, `change_id`,
    значения из предыдущего шага и `passed` (`true` или `false`). `svc_ids` – список строк.
    `change_id` должен совпадать с аргументом вызова. Поле `expected_mismatch` и другие
    дополнительные поля запрещены.
3. Передайте на верхнем уровне `change_id`, `basis_id` и текущий `expected_revision`. Проверьте
    `readiness` и `authorization` в результате. Запись `passed: false` сохраняется, но
    блокирует выдачу демонстрационного разрешения на реализацию.

Успешная запись результата еще не означает выдачу разрешения. Для подготовки проверок
по файлам проекта используйте [доверенный Python API](../development/api-reference/index.md#native-api).

## Формат ответа { #responses }

Читайте структурированные данные результата. В клиенте FastMCP используйте `structured_content`
или уже декодированное `.data`. Текстовые блоки не заменяют структурированный ответ.

- `StateResponse` содержит `property_spec`, `candidates`, `current_question` (объект или `null`),
  `evaluated_observations`, `decisions`, `verification_set`, `readiness`, `artifact_results`,
  `source_references` и `authorization` (объект или `null`). `observations` дублирует
  `evaluated_observations` и содержит наблюдения вместе с оценками.
- `ReadinessResponse` содержит `ready`, `evidence_mode` и список `diagnostics` с полями `code`
  и `message`. `evidence_mode: demo` обозначает заявленные результаты. `evidence_mode: native`
  обозначает режим подготовки файлов проекта. Ни один режим сам по себе не подтверждает
  готовность к реализации.

Чтобы проверить разрешение на реализацию конкретного изменения, вызовите `get_state`.
При `authorization: null` сервис не возвращает действующего разрешения. Если объект есть,
проверьте `readiness.ready` и `authorization.evidence_mode`. В режиме `demo` разрешение
демонстрационное: оно основано на заявленных результатах. Сверьте `authorization.change.change_id`
и `authorization.change.scope` с нужным изменением, а `authorization.generated_set_revision`
с `verification_set.revision`. При публикации в Git также сверьте
`artifact_results[].commit_id` и `artifact_results[].changed_paths` для опубликованных записей.

## Редакции { #revisions }

| Поле | Что обозначает |
| --- | --- |
| `session_revision` | Редакция сессии. Передавайте ее целым числом в `expected_revision` при `apply_answer`, `approve_rule` и `record_prepared_checks`. Строки, числа с плавающей точкой и логические значения не подходят. |
| `project_revision`, `artifact_revision` | Верхнеуровневые поля с тем же значением, что и `session_revision`. |
| `property_spec.revision` | Редакция текущего свойства. В записи решения `property_spec` описывает свойство на момент ответа. |
| `verification_set.revision`, `verification_set.requirement_revision.revision` | Редакции локального комплекта и требования. В записи демонстрационной проверки используйте `verification_set.requirement_revision.revision`. |
| `artifact_results[].revision`, `artifact_results[].source_verification_set_revision` | Редакция отдельного артефакта и редакция комплекта, из которого он получен. |

## Ошибки инструмента { #tool-errors }

| Код в сообщении | Действие |
| --- | --- |
| `project_precondition` | Вызовите `open_project`. Для другой пары проекта и сессии запустите отдельный сервис. |
| `revision_conflict` | Повторите `open_project` с той же парой. Прочитайте новую редакцию и проверьте вопрос перед новым решением. |
| `persistence_conflict` | Проверьте состояние базы, сессии и рабочей копии, если она используется. |
| `workspace_reconciliation` | Сверьте ожидающую запись и историю Git. Не удаляйте запись и не создавайте замещающий коммит. См. [руководство Git](../guides/git-workspace.md). |
| `operation_rejected` | Проверьте аргументы и допустимость операции в текущем состоянии. |

Ошибки схемы входа могут возникнуть до вызова сервисной операции. Ошибка операции с базой
может приходить как `State database operation failed.` без кода приложения.

## Диагностика результата { #diagnostics }

Даже успешный ответ может содержать `ready: false`. Чтение состояния перепроверяет привязку
разрешения к сохраненной редакции и, если настроен Git, к рабочей копии. Если проверка не
прошла, сервис перестает возвращать прежнее разрешение.

| Код в `diagnostics` | Действие |
| --- | --- |
| `stale_session` | Переоткройте ту же пару через `open_project`. `get_state` не загружает более новую редакцию вместо текущей. |
| `storage_unavailable` | Восстановите доступ к SQLite и снова вызовите `open_project`. |
| `workspace_drift`, `workspace_unavailable` | Проверьте рабочую копию и коммит по [руководству Git](../guides/git-workspace.md). После устранения причины вызовите `open_project` с той же парой: одного чтения для повторной проверки разрешения недостаточно. |
| `invalid_prepared_checks` | Проверьте исходные результаты и повторите подготовку для актуальной редакции. |
| `invalid_managed_artifacts` | Проверьте идентификаторы, редакции и содержимое управляемых записей в SQLite. Прежнее разрешение использовать нельзя. |
| `open_question`, `rule_not_approved`, `prepared_check_failed` | Закройте вопрос, утвердите правило или исправьте проверку по `message`. См. [подготовку проверок](../guides/prepare-checks.md). |

Если `authorization` равно `null`, разрешение отсутствует. Проверьте записи в `diagnostics`
и результаты подготовки проверок. Для определения готовности используйте `ready`.
