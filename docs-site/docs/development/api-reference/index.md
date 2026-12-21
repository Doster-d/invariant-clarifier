# Справочник API

## Назначение

Эта страница описывает публичный Python API Invariant Clarifier и границу между ним и MCP.
См. [текущие возможности и целевую архитектуру](../../architecture/overview.md).

Справочник собирается стандартным плагином `mkdocstrings` из исходного кода. Плагин:

- читает Google-style docstring;
- показывает сигнатуры и type hints;
- строит таблицы параметров, результатов и исключений;
- обновляет страницы модулей без ручного списка объектов;
- скрывает исходный код и оставляет ссылку на публичный контракт.

## Быстрый пример: согласовать наблюдение

```python
from invariant_clarification import (
    ClarificationAnswer,
    duplicate_removal_session,
)

session, question = duplicate_removal_session()
print(question.observation.value)

decision = session.apply_answer(
    question.question_id,
    ClarificationAnswer.ACCEPT,
    source='operator',
    basis='the selected observation is valid',
)
```

Сессия сохраняет решение и исключает кандидата с противоположным вердиктом.
Один пример не утверждает правило автоматически.
Поле `decision.property_spec` хранит свойство на момент ответа. При добавлении новой трактовки
сессия учитывает и предыдущие ответы. Если они исключают трактовку, `conflicting_question_id`
указывает на первый вопрос, ответ на который ей противоречит.

Чтобы сравнить наблюдения без изменения сессии, вызовите
`select_distinguishing_question` из `invariant_clarification.session.selection`.
Метод `session.select_question` записывает оценки и меняет редакцию даже без нового
вопроса. Если вопрос уже открыт, метод возвращает его без изменения сессии.

## Быстрый пример: проверить один кандидат

```python
from invariant_clarification import (
    Observation,
    OracleCandidate,
    Property,
    Verdict,
    evaluate_candidate,
)

property_spec = Property(
    property_id='deduplicate',
    revision=1,
    description='Remove repeated values',
    scope='one list operation',
    required_data=('input', 'result'),
)
candidate = OracleCandidate(
    candidate_id='keep-one',
    interpretation='Keep one copy of each value',
    property_id=property_spec.property_id,
    property_revision=property_spec.revision,
    scope=property_spec.scope,
    required_data=property_spec.required_data,
    applicability_expression='true',
    sufficiency_expression='true',
    predicate_expression='result == [1, 2, 3]',
)
observation = Observation.from_value(
    {'input': [1, 2, 2, 3], 'result': [1, 2, 3]},
)

evaluation = evaluate_candidate(candidate, observation)
assert evaluation.verdict is Verdict.P
```

`P`, `F`, `U`, `NA` и `ERROR` являются разными исходами. Ошибка CEL не
превращается в неопределённость.

## Быстрый пример: сохранить редакцию

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from invariant_clarification import ClarificationAnswer, duplicate_removal_session
from invariant_clarification.persistence.sqlite import SessionStore

session, question = duplicate_removal_session()
with TemporaryDirectory() as work:
    store = SessionStore(Path(work) / 'state.sqlite3')
    store.save(session)
    before = session.revision
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    store.save(session)
    assert store.load(session.session_id, revision=before).current_question == question
    assert store.load(session.session_id).current_question is None
```

Параметр `revision` задаёт версию сессии, а не редакцию свойства.
`store.revisions(session.session_id)` возвращает номера сохранённых версий.
Если указанной версии нет, `load` вызывает `KeyError`.

## Контракт исходов

| Исход | Значение |
| --- | --- |
| `P` | Свойство выполнено для наблюдения |
| `F` | Свойство нарушено для наблюдения |
| `U` | Данных недостаточно для решения |
| `NA` | Свойство неприменимо |
| `ERROR` | Получение наблюдения или вычисление завершилось технической ошибкой |

## Публичные точки входа

| Задача | Поддерживаемый импорт |
| --- | --- |
| Оценка кандидата и согласование свойства | `invariant_clarification`: модели ядра, `evaluate_candidate`, `ClarificationSession`, `duplicate_removal_session` |
| Прямое сохранение сессии без сервиса | `invariant_clarification.persistence.sqlite`: `SessionStore` |
| Локальный сервис и MCP | `invariant_clarification.service`: `LocalVerificationService`, `StateResponse`, `ReadinessResponse`, `create_mcp_server`, `run_mcp_server` |
| TUI | `invariant-clarifier tui`; см. [запуск и настройку](../getting-started.md) |

`SessionStore` предназначен для самостоятельного использования ядра. Клиенты сервиса
работают через прикладные операции и не пишут в его базу напрямую.

Импортируйте модели из `invariant_clarification`, а операции проверки требований —
из `invariant_clarification.verification`.

### MCP и демонстрационный сценарий

Сервер принимает подключения только через loopback. Первое успешное обращение к
`open_project` выбирает проект и сессию для всех клиентов этого экземпляра сервиса.
Повторное открытие той же пары допустимо; смена пары требует другого экземпляра.

Оба режима запуска `tui` используют `McpVerificationClient`. Без `--url` клиент
обращается к MCP-серверу в том же процессе. Чтобы встроить TUI в Python-приложение,
передайте подключённый клиент FastMCP в `McpVerificationClient.from_fastmcp_client`.
Создайте `DuplicateRemovalApp` с полученным клиентом и сохраняйте подключение до выхода из TUI.

HTTP-сервер не проверяет личность клиента. Любой процесс с доступом к порту может
читать сессию, отвечать и утверждать правило. В Git-режиме такой процесс может
инициировать локальный коммит. Используйте HTTP только на изолированной машине
с доверенными процессами. Для работы без HTTP запускайте `tui` без `--url`.

MCP сохраняет источник с префиксом `mcp:unverified:`. Следующая за ним строка
передаёт заявление клиента, а не подтверждение личности. Поле `basis` хранит
основание решения. Не считайте такое решение дословным ответом участника эксперимента.

Откройте проект через `open_project`. Передавайте `session_revision` как
`expected_revision` в `apply_answer`, `approve_rule` и `record_prepared_checks`.
Для ответа `propose` передайте `proposed_candidate`. Для других ответов не передавайте
это поле. Сервис принимает предложение без статуса или со статусом `active`.
Ядро исключает трактовку, если она противоречит ранее принятому решению.
`expected_revision` принимает только целые числа. `revision_conflict` означает, что
нужно снова открыть сессию и получить новую редакцию. При `project_precondition` откройте
проект или запустите другой экземпляр сервиса для другой сессии. При `persistence_conflict`
проверьте состояние хранилища и рабочей копии. `record_prepared_checks` принимает
сведения для демонстрационного G2, но не запускает проверки и не принимает квитанции
подготовки файлов проекта.
Передайте `svc_ids` как список строк. Не добавляйте `expected_mismatch`:
такой результат требует квитанции подготовки.

`project_revision` и `artifact_revision` обозначают ту же редакцию сессии.
Редакцию отдельного артефакта смотрите в `artifact_results[].revision`.
Проверяйте `evidence_mode` в результатах готовности и авторизации: `demo` означает
данные клиента, `native` — режим подготовки файлов проекта. Сам режим не даёт G2.

Если другой экземпляр сервиса сохранил новую редакцию, прежний G2 недействителен.
При `stale_session` вызовите `open_project` с теми же идентификаторами проекта и сессии.
Проверьте новый вопрос до повторного ответа. При `storage_unavailable` сначала
восстановите доступ к базе. При `workspace_reconciliation` проверьте журнал незавершённой
записи и историю Git. Не удаляйте запись и не создавайте новый коммит вручную.
При `invalid_prepared_checks` сервис не восстановил G2: данные проверок отсутствуют или
повреждены. Проверьте исходные результаты и повторите подготовку для текущей редакции.
При `invalid_managed_artifacts` в SQLite нет полного набора согласованных артефактов.
Проверьте их идентификаторы, редакции и содержимое. Не используйте прежнее разрешение G2.

При прямом вызове из Python используйте исключения из `invariant_clarification.domain.errors`.
`ProjectStateError` означает, что сервису нужна другая привязка проекта или сессии.
При `RevisionConflictError` перечитайте сессию перед новым решением.
При `WorkspaceReconciliationError` сначала установите, создал ли Git коммит.
Повторите только исходную операцию с теми же данными.

В Git-режиме при обнаружении расхождения `get_state` не возвращает G2 и связанные с ним
сведения об авторизации, а `check_readiness` сообщает, что G2 не выдан. После устранения
расхождения снова вызовите `open_project` для той же пары: чтение само не восстанавливает G2.

### Доверенная подготовка проверок для файлов проекта

`project_root` задаёт рабочую копию для публикации. Он не загружает требование
из её файлов. Для новой сессии `LocalVerificationService` создаёт демонстрационный
пример удаления повторов. Проверьте свойство перед утверждением правила.
Для работы с файлами выберите `start_native_preparation(expected_revision=...)`.
После этого демонстрационные сведения MCP не могут выдать G2 для этой сессии.

Если передаёте собственное локальное хранилище в `LocalVerificationService`,
реализуйте `TransactionalArtifactRepository` из `invariant_clarification.service.artifacts`.
Тип `RevisionWrite` из того же модуля задаёт именованные параметры записи.
Записывайте артефакты через переданное соединение с той же базой SQLite.
Отдельная операция `ArtifactRepository.apply_revision` не входит в транзакцию сессии.

| Этап | Поддерживаемый импорт |
| --- | --- |
| Связать требование и его автоматизированные SVC с проверенным экспортом Reqstool | `invariant_clarification.reqstool_binding`: `resolve_reqstool_binding`, `ReqstoolBinding` |
| Задать проверку для SVC и цель pytest | `invariant_clarification.native_preparation.check_binding`: `NativeCaseCheck`; `invariant_clarification.atdd_preparation`: `ExpectedCheck` |
| Сгенерировать файлы CEL и pytest | `invariant_clarification.native_preparation.check_generation`: `generate_native_check`, `NativeCheckPlan`, `PythonReturnTarget` |
| Задать пути к исходным артефактам и зафиксировать утверждённое правило | `invariant_clarification.native_preparation.decision_binding`: `NativeAuthorityPaths`, `native_rule_stamp` |
| Собрать сведения о запуске и квитанцию подготовки | `invariant_clarification.native_preparation.receipt`: `NativePreparationScope`, `NativeRunEvidence`, `observe_native_run`, `make_native_receipt`, `NativePreparationReceipt` |
| Передать согласованные файлы сервису | `invariant_clarification.service.artifacts`: `NativeArtifactEdit` |

1. Передайте привязку Reqstool в `native_verification_set`. Для каждой SVC вызовите
   `generate_native_check`. Функция возвращает план и не записывает файлы.
2. Подготовьте изолированную копию утверждённого коммита. Проверьте исходные артефакты.
   Запишите каждую пару «относительный путь — байты» из `plan.files` в эту копию.
3. Укажите в `NativePreparationScope` исходный коммит, нормативные пути и `rule_stamp`
   утверждённого правила. Вызовите `observe_native_run(scope, plans, root, run)`.
   Здесь `root` — корень копии. Функция `run(plugin)` должна запустить pytest из этого
   корня для всех `plan.goal.check.node_id`, зарегистрировать `plugins=[plugin]`
   и вернуть код завершения. Изоляцию обеспечивает вызывающая сторона.
4. Передайте в `make_native_receipt` область действия, привязку, планы, результат запуска,
   проверенные байты файлов и `authority_paths`. Без подтверждения исходных артефактов
   квитанция не разрешает публикацию.
5. Передайте в `publish_native_preparation` квитанцию, текущую `expected_revision`
   и по одному `NativeArtifactEdit` для каждого проверенного файла. Для неизменённых
   файлов укажите одинаковые байты до и после операции. Метод доступен только из Python.

Если нужно внести согласованную правку текста QA или DEC в отдельной рабочей копии,
используйте `AuthorizedSpecMgrTarget` и `apply_specmgr_edit` из
`invariant_clarification.specmgr_artifacts`. Этот адаптер не записывает состояние сессии
и не выдаёт G2.

## Страницы объектов

Плагин `api-autonav` автоматически создает страницы для публичных модулей,
классов и функций. Откройте подраздел **Справочник API** в навигации слева.

В разделе доступны модели `domain`, CEL-оценка `oracle`, переходы `session`, хранилище
`persistence`, локальный `service` и модули подготовки проверок. Используйте указанные
выше публичные импорты, а не модули реализации с именами, начинающимися на `_`.
