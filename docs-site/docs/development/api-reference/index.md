# Справочник API

## Назначение

Эта страница описывает публичный Python API Invariant Clarifier.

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

session.apply_answer(
    question.question_id,
    ClarificationAnswer.ACCEPT,
    source='operator',
    basis='the selected observation is valid',
)
```

Сессия сохраняет решение и исключает кандидата с противоположным вердиктом.
Один пример не утверждает правило автоматически.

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

from invariant_clarification import duplicate_removal_session
from invariant_clarification.persistence.sqlite import SessionStore

session, _ = duplicate_removal_session()
store = SessionStore(Path('state.sqlite3'))
store.save(session)
restored = store.load(session.session_id)
assert restored.to_dict() == session.to_dict()
```

## Контракт исходов

| Исход | Значение |
| --- | --- |
| `P` | Свойство выполнено для наблюдения |
| `F` | Свойство нарушено для наблюдения |
| `U` | Данных недостаточно для решения |
| `NA` | Свойство неприменимо |
| `ERROR` | Получение наблюдения или вычисление завершилось технической ошибкой |

## Полный объектный API

Плагин `api-autonav` автоматически создает страницы для публичных модулей,
классов и функций. Откройте подраздел **Справочник API** в навигации слева.

Страницы группируются по слоям пакета:

- `domain`: модели, наблюдения, вердикты и ошибки;
- `oracle`: вычисление CEL-кандидатов;
- `session`: вопросы, ответы и переходы сессии;
- `persistence`: сохранение и восстановление состояния;
- корень пакета: публичные фабрики и демонстрационные сценарии.
