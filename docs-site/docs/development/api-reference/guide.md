---
type: api
description: Пример работы с ядром и SQLite, вердикты, редакции и исключения Python API.
---

# Руководство по Python API

Используйте Python API, чтобы оценить наблюдение, записать решение и восстановить снимок сессии.
Начните с [поддерживаемых импортов](index.md#public-imports). Сигнатуры и параметры приведены
в [сгенерированном справочнике Python](../../reference/python.md).

## Оценить наблюдение и восстановить снимок { #core-sqlite }

Понадобятся Python и `uv`, как в [быстром старте](../../quickstart/first-run.md).
Пример использует встроенный сценарий удаления повторов. Он создает временную базу SQLite,
не запускает сервер и не использует файлы целевого проекта.

1. Из корня репозитория выполните:

    ```bash
    uv run --locked python - <<'PY'
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from invariant_clarification import (
        ClarificationAnswer,
        Verdict,
        duplicate_removal_session,
        evaluate_candidate,
    )
    from invariant_clarification.persistence.sqlite import SessionStore

    session, question = duplicate_removal_session()
    verdicts = {
        candidate.candidate_id: evaluate_candidate(candidate, question.observation).verdict
        for candidate in session.candidates
    }
    assert verdicts == {'C1': Verdict.F, 'C2': Verdict.P}
    print(f'C1={verdicts["C1"]}, C2={verdicts["C2"]}')

    with TemporaryDirectory() as work:
        store = SessionStore(Path(work) / 'state.sqlite3')
        store.save(session)
        before = session.revision
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.ACCEPT,
            source='operator',
            basis='The selected observation is valid for this example.',
        )
        store.save(session)

        assert store.load(session.session_id, revision=before).current_question == question
        restored = store.load(session.session_id)
        assert restored.current_question is None
        assert [candidate.candidate_id for candidate in restored.active_candidates] == ['C2']
        assert not restored.approvals
        print('saved revisions:', store.revisions(session.session_id))
        print('decision:', restored.decisions[-1].answer)
    PY
    ```

2. Сравните вывод:

    ```text
    C1=F, C2=P
    saved revisions: (1, 2)
    decision: accept
    ```

**Результат:** в первой редакции вопрос открыт. Во второй редакции решение `accept` исключило
`C1` и закрыло вопрос. Правило еще не утверждено. Пример проверяет заданное наблюдение
`[1, 2, 2, 3] → [1, 3]`, поэтому его вывод не подтверждает общее правило удаления повторов.

## Модели и форматы { #models }

`Observation.from_value` принимает JSON-совместимый объект. `evaluate_candidate` оценивает
переданные данные. Вызов не запускает целевую программу. Исключение целевой программы
можно включить в наблюдение. См. [интеграцию CEL](../../integrations/cel.md).

| `Verdict` | Значение |
| --- | --- |
| `P` | Предикат истинен на применимом наблюдении с достаточными данными. |
| `F` | Предикат ложен на применимом наблюдении с достаточными данными. |
| `U` | Данных недостаточно для оценки. |
| `NA` | Свойство неприменимо к наблюдению. |
| `ERROR` | Техническая ошибка наблюдения или вычисления. Проверьте диагностику результата. |

`select_distinguishing_question` сравнивает переданные наблюдения без записи в сессию.
`session.select_question` записывает оценки и меняет редакцию, даже если различий для нового
вопроса нет. Если вопрос уже открыт, метод возвращает его без изменений.

`decision.property_spec` сохраняет свойство на момент ответа. При добавлении трактовки
сессия учитывает прошлые ответы `accept` и `reject`. Если они исключают трактовку,
`conflicting_question_id` указывает на первый вопрос, ответ на который ей противоречит.

## Редакции { #revisions }

| Поле или параметр | Что обозначает |
| --- | --- |
| `session.revision`, `SessionStore.load(..., revision=...)` | Редакцию снимка сессии. Без параметра `revision` хранилище читает последнюю сохраненную редакцию. `SessionStore.revisions(session_id)` перечисляет только сохраненные номера. |
| `property_spec.revision` | Редакцию свойства. При явном утверждении правила она увеличивается. |
| `verification_set.revision`, `verification_set.requirement_revision.revision` | Редакции локального комплекта проверок и требования в этом комплекте. Версии внешнего требования и его сценариев проверки (SVC) хранятся отдельно в `ReqstoolBinding`. |

Поля редакций для вызова локального сервиса описаны в
[справочнике MCP](../../reference/mcp.md#revisions).

## Ошибки Python { #python-errors }

| Исключение | Действие |
| --- | --- |
| `KeyError` из `SessionStore.load` | Проверьте ID сессии и сохраненные редакции. Для отсутствующей редакции хранилище не подставляет другую. |
| `StoredStateError` | Проверьте снимок в SQLite. Его формат или привязка повреждены. |
| `ProjectStateError` | Откройте нужную пару проекта и сессии. Для смены уже открытой пары создайте другой экземпляр сервиса. |
| `RevisionConflictError` | Откройте прежнюю пару повторно и проверьте новое состояние перед изменением. |
| `WorkspaceReconciliationError` | Сверьте ожидающую запись и историю Git. Повторите только исходную операцию с теми же данными после сверки. См. [руководство Git](../../guides/git-workspace.md). |
| `PersistenceConflictError` | Проверьте согласованность операции с сохраненным снимком и состоянием рабочей копии. |

Именованные ошибки сервиса и хранилища импортируйте из `invariant_clarification.domain.errors`.
Если ловите `PersistenceConflictError`, сначала обработайте перечисленные выше подклассы.

## Обновить справочник из исходного кода { #build-api-docs }

1. Обновите типы и описания публичных объектов в `src/invariant_clarification/`.
2. Из корня репозитория выполните `make docs-api`.
3. В `docs-site/site/` откройте сгенерированный справочник и проверьте измененную сигнатуру.
