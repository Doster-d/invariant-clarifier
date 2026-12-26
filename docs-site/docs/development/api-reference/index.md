---
type: landing
description: Поддерживаемые импорты Python для ядра, локального сервиса и подготовки проверок.
---

# Справочник API

Выберите интерфейс по границе доступа. Вызовы ядра и локального сервиса выполняются в процессе
Python. Отдельный клиент работает с сервисом через MCP и не записывает данные напрямую в его SQLite.

<div class="grid cards" markdown>

-   **Начать с ядра**

    [Оцените наблюдение и восстановите редакцию из SQLite](guide.md#core-sqlite).

-   **Прочитать контракт моделей**

    [Сопоставьте вердикты, редакции и исключения Python](guide.md#models).

-   **Найти сигнатуру**

    [Откройте справочник Python из исходного кода](../../reference/python.md).

-   **Подключить отдельный клиент**

    [Запустите клиент через MCP на loopback](../../integrations/mcp.md#loopback-example).

</div>

## Публичные точки входа { #public-imports }

| Задача | Путь импорта | Объекты |
| --- | --- | --- |
| Оценить наблюдение и уточнить свойство | `invariant_clarification` | `Observation`, `Property`, `OracleCandidate`, `Verdict`, `evaluate_candidate`, `ClarificationSession`, `ClarificationAnswer`, `duplicate_removal_session` |
| Сравнить наблюдения без записи в сессию | `invariant_clarification.session.selection` | `select_distinguishing_question` |
| Хранить снимки отдельной сессии | `invariant_clarification.persistence.sqlite` | `SessionStore` |
| Сформировать комплект проверок и оценить его готовность | `invariant_clarification.verification` | `RequirementRevision`, `generate_verification_set`, `assess_readiness`, `authorize_implementation` |
| Управлять сессией через локальный сервис | `invariant_clarification.service` | `LocalVerificationService`, `StateResponse`, `ReadinessResponse` |
| Создать MCP-сервер в процессе или запустить слушатель | `invariant_clarification.service` | `create_mcp_server`, `run_mcp_server` |
| Встроить демонстрационный TUI | `invariant_clarification.tui` | `McpVerificationClient`, `DuplicateRemovalApp` |
| Запустить task-independent live-сеанс | `invariant_clarification.live` | `ClarificationContext`, `LiveSession`, `LiveState`, `LiveClarificationApp` |

Research package imports are separate. Use `invariant_clarification_experiments.live` for
`PreparedTask` and `LiveExperimentSession`, and `invariant_clarification_experiments.task` for
bundle validation and projections. These imports are not available from the application-only
distribution.

Чтобы встроить TUI, передайте уже подключенный клиент FastMCP в
`McpVerificationClient.from_fastmcp_client` и создайте `DuplicateRemovalApp` с полученным адаптером.
Держите подключение открытым до завершения приложения. Для запуска из терминала
см. [команду `tui`](../../reference/cli.md#tui).

Если передаете свой локальный репозиторий артефактов в `LocalVerificationService`, реализуйте
`TransactionalArtifactRepository` из `invariant_clarification.service.artifacts`. `RevisionWrite`
из того же модуля задает параметры записи. Сохраняйте записи через переданное соединение с базой
сессии. Отдельный вызов `ArtifactRepository.apply_revision` выполняется вне транзакции сессии.

## Доверенная подготовка проверок { #native-api }

Операции `start_native_preparation`, `native_verification_set` и `publish_native_preparation`
доступны в `LocalVerificationService` через Python. Для публикации нужны утвержденное правило,
привязанная рабочая копия и проверенная квитанция внешнего запуска. Порядок действий
и ограничения описаны в [руководстве по подготовке проверок](../../guides/prepare-checks.md).

SVC – сценарий проверки требования в Reqstool.

| Этап | Путь импорта | Объекты |
| --- | --- | --- |
| Связать требование и SVC с экспортом Reqstool | `invariant_clarification.reqstool_binding` | `resolve_reqstool_binding`, `ReqstoolBinding` |
| Задать проверку для SVC и узел pytest | `invariant_clarification.native_preparation.check_binding`; `invariant_clarification.atdd_preparation` | `NativeCaseCheck`; `ExpectedCheck` |
| Составить план файлов CEL и pytest | `invariant_clarification.native_preparation.check_generation` | `generate_native_check`, `NativeCheckPlan`, `PythonReturnTarget` |
| Задать пути к исходным артефактам и зафиксировать утвержденное правило | `invariant_clarification.native_preparation.decision_binding` | `NativeAuthorityPaths`, `native_rule_stamp` |
| Наблюдать внешний запуск и собрать квитанцию | `invariant_clarification.native_preparation.receipt` | `NativePreparationScope`, `NativeRunEvidence`, `observe_native_run`, `make_native_receipt`, `NativePreparationReceipt` |
| Передать проверенные файлы сервису | `invariant_clarification.service.artifacts` | `NativeArtifactEdit` |
| Применить отдельно согласованную правку текста QA или DEC | `invariant_clarification.specmgr_artifacts` | `AuthorizedSpecMgrTarget`, `apply_specmgr_edit` |

`generate_native_check` возвращает план; вызывающая сторона размещает его файлы в изолированной
копии и запускает pytest. При вызове `publish_native_preparation` передайте текущую
`session_revision` в `expected_revision` и по одному `NativeArtifactEdit` на проверенный файл,
включая неизмененные файлы с одинаковыми байтами до и после. После публикации сверьте наличие
разрешения в `authorization`, его привязку к нужному изменению и редакции комплекта, а также
коммит в записях публикации. См. [проверку состояния](../../reference/mcp.md#responses)
и [публикацию в Git](../../guides/git-workspace.md#publish).

`apply_specmgr_edit` работает отдельно: не меняет сессию и не выдает разрешение на реализацию.
См. [интеграцию SpecMgr](../../integrations/specmgr.md).

Используйте пути импорта из этой страницы. Модули с именами на `_` относятся к реализации.
