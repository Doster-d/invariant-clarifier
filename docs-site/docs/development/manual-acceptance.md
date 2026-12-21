---
type: test-guide
description: Ручная проверка панелей TUI, восстановления сессии и привязки разрешения на реализацию к коммиту.
---

# Ручной протокол приемки

Протокол описывает ожидаемые результаты трех ручных сценариев проверки (SVC). В
[реестре результатов](https://github.com/Doster-d/invariant-clarifier/blob/main/docs/reqstool/manual_verification_results.yml)
есть `MVR_CORE_APP_0003.3a_WORKSPACE` только для `SVC_CORE_APP_0003.3a`. Эта запись не подтверждает
прохождение сценариев TUI и сквозной приемки. Автоматический тест не заменяет запись результата
ручной проверки (MVR).

## Подготовка { #prerequisites }

Нужны [установленное окружение разработки](getting-started.md#checkout), три терминала,
Bash, Git и свободный порт `8000`. Используйте только синтетические данные. Сохраните
`git rev-parse HEAD` из рабочей копии продукта и дату прогона.

!!! warning "Изолируйте приемочный сервис"
    HTTP-сервис доступен локальным процессам и не проверяет их личность.
    Используйте доверенную среду и отдельные базы. Если запуск завершился ошибкой
    или порт уже занят, не подключайте TUI до устранения причины.

1. В первом терминале из корня репозитория выполните `ACCEPTANCE=$(mktemp -d)` и
    `printf '%s\n' "$ACCEPTANCE"`. Укажите тот же абсолютный путь в переменной `ACCEPTANCE`
    в третьем терминале. Там же сохраните код из [проверки текущего правила](#demo-evidence)
    в файл `$ACCEPTANCE/record-check.py`.
2. Запустите сервис из первого терминала. Дождитесь сообщения о прослушивании `127.0.0.1:8000`.

    ```bash
    uv run --locked invariant-clarifier serve --host 127.0.0.1 --port 8000 \
      --database "$ACCEPTANCE/answer.sqlite3"
    ```

3. Из второго терминала в корне репозитория запустите клиент. Для последующих подключений
    повторяйте эту команду:

    ```bash
    uv run --locked invariant-clarifier tui --url http://127.0.0.1:8000/mcp
    ```

Для независимой проверки подключения есть [сценарий MCP](../integrations/mcp.md#loopback-example).
Он меняет состояние собственной сессии. Для чтения сессии приемки запускайте скрипт
с аргументом `state` в третьем терминале.

## Панели TUI и восстановление { #tui-and-restart }

Для `SVC_CORE_APP_0004.3` сохраните видимый результат каждой панели по шагам этой процедуры.
Для `SVC_CORE_APP_0005` выполните обе ветви и сохраните итоговое состояние после перезапуска.
Ответ `Reject` закрывает вопрос, поэтому предложение проверяется отдельно на новой базе.

### Ветвь A. Отсрочка и отклонение

1. В `Candidates` найдите два активных кандидата `C1` и `C2`. В `Observations` проверьте
    оба результата для `[1, 2, 2, 3]`: для `[1, 2, 3]` – `C1=P, C2=F`, для `[1, 3]` –
    `C1=F, C2=P`. В `Question` должен быть вопрос о `[1, 3]`.
2. Нажмите `d` (**Defer**). Проверьте `Decisions: defer`. Вопрос и активные кандидаты
    должны остаться прежними.
3. Нажмите `r` (**Reject**). Проверьте `Decisions: defer, reject`, `Question: resolved`
    и исключение `C2`. Проверьте `Readiness: blocked` и отсутствие `Approved rule revision:`.
4. Сохраните экран и ответ MCP для этой ветви. Закройте TUI клавишей `q`, остановите сервис
    через `Ctrl+C`.

### Ветвь B. Предложение, утверждение и перезапуск

1. Запустите ту же команду сервиса с `--database "$ACCEPTANCE/proposal.sqlite3"` и подключите
    TUI. Проверьте исходные кандидаты, наблюдения, вердикты и вопрос, как в ветви A.
2. Нажмите `n` (**Propose**). Проверьте появление `C1-proposal-2`,
    `Decisions: propose` и `Question: resolved`.
3. Нажмите `p` (**Approve**). В `Artifacts` найдите `approved_rule: committed`
    и `Approved rule revision:`. Сохраните его редакцию артефакта. Вызов `open_project`
    должен вернуть `artifact_results` с `kind: approved_rule` и
    `artifact.candidate_id: C1-proposal-2`. Проверьте `Readiness: blocked (evidence mode: demo)`
    и `authorization: null`. Утверждение правила само по себе не дает разрешения на реализацию.
4. Закройте TUI и остановите сервис. Повторите запуск с той же базой `proposal.sqlite3`
    и подключите TUI. В `Decisions` и `Artifacts` должны появиться прежнее решение,
    утверждение и та же редакция артефакта. У готовности должно сохраниться состояние
    `blocked`. Сохраните финальный экран и ответ `open_project`.

**Результат:** видны результаты отдельных действий TUI и восстановленное утверждение с его
артефактом. Этот прогон не проверяет привязку разрешения к коммиту Git.

## Коммит и демонстрационное разрешение на реализацию { #workspace-commit }

Для `SVC_CORE_APP_0003.3a` используйте отдельный временный репозиторий с настроенным
автором коммитов и доверенной конфигурацией Git. Остановите сервис предыдущей ветви.
Подробнее о режиме см. [публикацию в рабочем каталоге Git](../guides/git-workspace.md).

1. В первом терминале создайте репозиторий и два посторонних изменения:

    ```bash
    workspace="$ACCEPTANCE/workspace"
    git init "$workspace"
    git -C "$workspace" config user.name "Example Operator"
    git -C "$workspace" config user.email "operator@example.invalid"
    printf 'baseline\n' > "$workspace/unstaged.txt"
    git -C "$workspace" add unstaged.txt
    git -C "$workspace" commit -m "chore: create synthetic fixture"
    printf 'staged\n' > "$workspace/staged.txt"
    git -C "$workspace" add staged.txt
    printf 'changed\n' > "$workspace/unstaged.txt"
    git -C "$workspace" rev-parse HEAD
    git -C "$workspace" diff --cached
    git -C "$workspace" diff
    ```

    Сохраните исходные `HEAD` и оба diff.
2. Запустите сервис:

    ```bash
    uv run --locked invariant-clarifier serve --host 127.0.0.1 --port 8000 \
      --database "$ACCEPTANCE/workspace.sqlite3" --project-root "$workspace"
    ```

    Подключите TUI. Нажмите `a` (**Accept**). Проверьте `Decisions: accept`, закрытый вопрос
    и единственного активного кандидата `C2`.
    Нажмите `p` (**Approve**). Убедитесь, что готовность к реализации осталась заблокированной
    (`Readiness: blocked`), разрешения нет (`authorization: null`), а `HEAD` прежний.
3. В третьем терминале запустите скрипт проверки с аргументом `fail`.
    Сохраните наблюдение, вердикт `F` и ответ MCP с `authorization: null`.
    Нажмите `F5` в TUI. Проверьте `Readiness: blocked` и прежний `HEAD` временного репозитория.
4. Запустите скрипт с аргументом `pass`. Сохраните вердикт `P` и ответ MCP. В ответе ожидаются
    `readiness.ready: true`, `readiness.evidence_mode: demo` и объект `authorization` с
    `evidence_mode: demo`. Это демонстрационное разрешение на реализацию: сервис учитывает
    заявленный результат, но сам не запускает проверку. Нажмите `F5`. Сохраните экран с
    `Readiness: ready (evidence mode: demo)` и `Implementation authorization: authorized`.
    Номер в строке `Authorization revision:` должен совпасть с
    `authorization.generated_set_revision`.
5. В `artifact_results` найдите управляемые записи с непустым `commit_id`. Сопоставьте содержимое
    файла `authorization.json` с полем `authorization` верхнего уровня. Для записи о разрешении
    проверьте статус `authorized`. Сверьте `commit_id` каждой управляемой записи с
    `git -C "$workspace" rev-parse HEAD` и сохраните их `revision`.
    Сверьте множество `changed_paths` с выводом
    `git -C "$workspace" show --format= --name-only <commit_id>`, подставив полученный ID.
    Под `.invariant-clarification/artifacts/` ожидаются `current.json` и пять файлов
    `requirement.json`, `verification.json`, `change.json`, `decision.json`, `authorization.json`
    в `revisions/<revision>/`. Подставьте редакцию управляемых записей.
    `git -C "$workspace" show -s --format=%P <commit_id>` должен вывести исходный `HEAD`
    как единственного родителя коммита.
    Снова выполните `git -C "$workspace" diff --cached` и `git -C "$workspace" diff`.
    Оба вывода должны совпасть с исходными.
6. Закройте TUI и остановите сервис. Запустите их снова с теми же базой и `--project-root`.
    В третьем терминале запустите скрипт с аргументом `state`. Сверьте состояние готовности,
    объект `authorization`, `commit_id`, `changed_paths` и редакции с сохраненным ответом.
    Убедитесь, что TUI показывает прежние `Readiness: ready (evidence mode: demo)` и номер в
    `Authorization revision:`, а `HEAD` указывает на тот же коммит.
7. Отдельно проверьте конфликт редакций: запустите скрипт с `pass` и вторым аргументом,
    равным `session_revision` из сохраненного ответа на `fail`. Ожидается ошибка
    `revision_conflict: Project or session state has changed.`.
    Повторный запуск `state` должен вернуть тот же объект разрешения, то же состояние готовности
    и те же редакции артефактов. `HEAD` должен совпасть с зафиксированным после `pass`.

**Ожидаемый результат:** в Git появляется один коммит управляемых артефактов. После перезапуска
демонстрационное разрешение связано с тем же коммитом и редакцией. Посторонние изменения
сохраняются в индексе и рабочем дереве.

## Проверка текущего правила { #demo-evidence }

Скрипт ниже проверяет CEL для утвержденного `C2` на одном входе. Вариант `fail` берет по одному
экземпляру каждого значения. Вариант `pass` оставляет только значения, встречающиеся один раз.
Скрипт вычисляет вердикт локально, передает по MCP фактический результат, проверяет
готовность и разрешение в ответе, затем печатает ответ.
Вариант `state` только открывает или восстанавливает текущую сессию и печатает ее состояние.
Вычисление CEL в этом примере не запускает pytest и не проверяет произвольный проект.

```python
import asyncio
import json
import sys

from fastmcp import Client

from invariant_clarification import Observation, OracleCandidate, evaluate_candidate


async def main():
    mode = sys.argv[1]
    assert mode in ('state', 'fail', 'pass')
    async with Client('http://127.0.0.1:8000/mcp') as client:
        reply = await client.call_tool('open_project', {})
        state = reply.structured_content
        if mode == 'state':
            print(json.dumps(state, indent=2))
            return

        approved = next(
            item['artifact'] for item in state['artifact_results']
            if item['kind'] == 'approved_rule'
        )
        assert approved['candidate_id'] == 'C2', 'Approve C2 through TUI first.'
        candidate = OracleCandidate.from_dict(next(
            item for item in state['candidates'] if item['candidate_id'] == 'C2'
        ))
        trace = state['verification_set']['requirement_revision']
        assert candidate.interpretation == approved['rule']
        assert candidate.predicate_expression == trace['predicate_expression']
        values = [1, 2, 2, 3]
        result = (
            list(dict.fromkeys(values)) if mode == 'fail'
            else [value for value in values if values.count(value) == 1]
        )
        observation = {'input': values, 'result': result}
        verdict = evaluate_candidate(candidate, Observation.from_value(observation)).verdict
        print(json.dumps({'observation': observation, 'verdict': verdict}), flush=True)
        assert verdict == {'fail': 'F', 'pass': 'P'}[mode]

        change_id = 'acceptance-demo-change'
        reply = await client.call_tool('record_prepared_checks', {
            'change_id': change_id,
            'basis_id': 'acceptance-demo-basis',
            'expected_revision': int(sys.argv[2]) if len(sys.argv) > 2
            else state['session_revision'],
            'checks': [{
                'check_id': f'acceptance-c2-{mode}',
                'change_id': change_id,
                **{key: trace[key] for key in ('scope', 'requirement_id', 'revision', 'svc_ids')},
                'passed': verdict == 'P',
            }],
        })
        recorded = reply.structured_content
        readiness = recorded['readiness']
        assert readiness['evidence_mode'] == 'demo'
        assert readiness['ready'] is (mode == 'pass')
        authorization = recorded['authorization']
        if mode == 'fail':
            assert authorization is None
        else:
            assert isinstance(authorization, dict)
            assert authorization['evidence_mode'] == 'demo'
            revision = authorization['generated_set_revision']
            assert revision == recorded['verification_set']['revision']
            published = next(
                item for item in recorded['artifact_results']
                if item['kind'] == 'authorization'
            )
            assert published['artifact'] == authorization
            assert published['status'] == 'authorized'
            assert published['source_verification_set_revision'] == revision
            assert published['commit_id']
        print(json.dumps(recorded, indent=2))


asyncio.run(main())
```

Запустите из корня рабочей копии продукта:

```bash
NO_PROXY=127.0.0.1 no_proxy=127.0.0.1 \
  uv run --locked python "$ACCEPTANCE/record-check.py" state
```

Замените `state` на `fail` или `pass` в указанном шаге. Для проверки конфликта добавьте
устаревшую редакцию после `pass`.
Полный контракт полей приведен в [справочнике MCP](../reference/mcp.md#record-prepared-checks).

## Доказательства ручного прогона { #evidence }

1. Для каждого SVC запишите фактические шаги, ожидаемые и наблюдаемые результаты,
    коммит продукта, дату и время, команды, идентификатор базы и ветвь прогона.
2. Приложите снимки по шагам и финальный экран. Сохраните структурированные ответы MCP
    с решениями, редакциями, состоянием готовности и объектом разрешения, если он выдан.
    Для проверки Git сохраните исходный и финальный `HEAD`, список путей коммита и
    результаты сравнения индекса и рабочего дерева.
3. Удалите из приложений закрытые данные и локальные секреты. Запись MVR публикуйте только после
    реального интерактивного прогона. Укажите фактически выполненные SVC. Невыполненный шаг и отказ
    фиксируйте отдельно; без наблюдаемого результата не отмечайте сценарий как пройденный.
