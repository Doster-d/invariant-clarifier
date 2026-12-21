# Участие в разработке

## Подготовка окружения

Полный набор проверок запускается на Ubuntu 24.04. Задание `windows-git` в
`.github/workflows/quality.yml` проверяет обмен данными с Git, тайм-аут и восстановление
после записи коммита на Windows Server 2025. Локальные команды можно выполнять
в Git Bash или PowerShell. Makefile выбирает Git Bash автоматически.
Установка описана в [docs/SETUP.md](docs/SETUP.md).

```bash
git clone git@github.com:Doster-d/invariant-clarifier.git
cd invariant-clarifier
make install
```

`make install` устанавливает зависимости из `uv.lock` и Git-хуки `pre-commit`, `commit-msg` и
`pre-push`. После локальных проверок `pre-push` передает те же refspecs (ветки, теги и удаления)
в remote `gitlab` в фоне. Синхронизация не блокирует основной push, но может завершиться до
отказа GitHub. В VS Code дополнительно выполнить `make extensions`. `make setup` объединяет эти
действия. Команды выполняются из корня репозитория.

## Структура проекта

| Путь                           | Назначение                                  |
| ------------------------------ | ------------------------------------------- |
| `src/invariant_clarification/domain/` | Модели, типы, валидация и ошибки      |
| `src/invariant_clarification/oracle/` | CEL-адаптер                           |
| `src/invariant_clarification/session/` | Агрегат и переходы сессии           |
| `src/invariant_clarification/persistence/` | SQLite-адаптер                   |
| `tests/unit/`                  | Модульные и property-based тесты             |
| `tests/integration/`           | Интеграционные тесты                          |
| `scripts/project.sh`           | Единые команды установки и проверок          |
| `config/schemas/`              | Локальные схемы конфигурации              |
| `docs/`                       | Исследовательские и проектные документы      |
| `docs/ppp/`                    | Краткий PPP в LaTeX                       |
| `docs/epp/`                    | Итоговый отчет (EPP)                      |
| `docs/tz/`                     | Техническое задание (SRS) и исходники схем |
| `docs/plan/`                   | Индивидуальный план проекта                |
| `docs/research/`              | Метод, протокол исследования и литература |
| `docs/presentation/`           | Презентация и исходный шаблон HSE Beamer  |

Для обычной разработки закрытые исходные материалы не нужны. Не изменяйте файлы, которые
не относятся к текущей задаче.

## Рабочий цикл

Создать отдельную ветку для изменения. Перед отправкой исправить форматирование и выполнить
проверки:

```bash
make format
make check
```

Для отдельных действий:

| Команда              | Действие                                      |
| -------------------- | --------------------------------------------- |
| `make lint`         | Ruff, полный WPS и ShellCheck                         |
| `make typecheck`    | Проверка типов ty                                    |
| `make check-local`         | Все локальные проверки без сетевого аудита       |
| `make test`               | Модульные, интеграционные тесты и покрытие >= 90% |
| `make spec-check`          | Структурная проверка OpenSpec и Reqstool         |
| `make spec-completeness`   | Полная Reqstool трассировка после реализации     |
| `make docs-api`            | Сборка API через Zensical и mkdocstrings          |
| `make docs-nav`            | Генерация навигации сайта из outline             |
| `make docs-nav-check`      | Проверка актуальности навигации сайта           |
| `make presentation`        | Два прохода XeLaTeX                              |
| `make ppp`             | Сборка краткого PPP                         |
| `make epp`          | Сборка итогового отчета (EPP)                          |
| `make srs`          | Сборка технического задания и его рисунков             |
| `make plan`         | Сборка индивидуального плана проекта                   |
| `make sync-gitlab`  | Необязательная репликация текущей ветки в GitLab       |
| `make docs-check`   | Проверка ссылок, библиографии и сборка документов      |
| `make doctor`       | Доступность системного софта                           |

Для запуска отдельных групп:

```bash
uv run --locked pytest tests/unit
uv run --locked pytest tests/integration
```

Для полного запуска используйте `make test`. Команда запускает coverage.py с проверкой покрытия
ветвей не ниже 90%. Property-based тесты используют Hypothesis.

`make check` должен завершиться успешно. Если сетевой аудит недоступен, указать это в описании
изменения и привести результат `make check-local`. CI на Ubuntu 24.04 запускает ту же команду
`make check`.

## Проверка КТ-02 без языковой модели

Из корня репозитория запустите [контрольные сценарии ядра](ROADMAP.md#контрольные-сценарии-ядра):

```bash
uv run --locked pytest -q \
  tests/unit/test_{candidate_binding,selection,evaluation,core_acceptance}.py \
  tests/unit/test_{answers,approval,approval_history,history_links,proposal_replay}.py \
  tests/integration/test_{demo,storage,revision_history,session_lineage}.py \
  tests/integration/test_{decision_context,legacy_decisions}.py
```

С-01–С-05 и С-10 проверяют выбор примера, пять вердиктов и исключение кандидатов.
С-06 и С-07 проверяют конфликт и отсрочку. В С-08 после утверждения правила доступны
исходная область действия и предыдущие версии сессии. С-09 относится к этапу 04.

Чтобы увидеть вопрос и отдельно утвердить правило на учебном примере, выполните в Bash:

```bash
uv run --locked python - <<'PY'
from invariant_clarification import ClarificationAnswer, duplicate_removal_session

session, question = duplicate_removal_session()
print(question.observation.to_dict(), question.score)
print({entry.candidate_id: entry.verdict.value for entry in question.evaluations})
decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
print(decision.excluded_candidate_ids, session.property_spec.status.value)
rule = session.approve_rule(
    candidate_id='C2', scope='one list operation', source='demo',
    basis='remove all occurrences of repeated values', question_id=question.question_id,
)
print(rule.rule, rule.scope, rule.property_revision)
PY
```

Для входа `[1, 2, 2, 3]` ядро выбирает результат `[1, 3]` с баллом 1.
Кандидат `C1` требует оставить по одной копии каждого значения и даёт `F`.
Кандидат `C2` требует удалить все вхождения повторяющихся значений и даёт `P`.
После принятия примера свойство остаётся открытым. Только `approve_rule` создаёт редакцию 2.

## Сообщения коммитов

Используется [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/). Формат:
`<type>(<scope>): <description>`. Scope необязателен; `!` перед двоеточием обозначает несовместимое
изменение.

```text
feat(invariants): add clarification choices
fix: preserve requirement versions
docs: simplify setup instructions
feat(api)!: change the requirement schema
```

`commit-msg` проверяет сообщение через Commitizen и останавливает некорректный коммит. Типы: `feat`,
`fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`, `bump`.
Служебные сообщения merge и fixup обрабатываются стандартными исключениями Commitizen. История
коммитов проверяется в `make check-local`, `make check` и CI. После обновления конфигурации
установить хук командой `make install` или `make hooks`.

## Стиль кода

Ruff отвечает за форматирование и свои правила; настоящий `wemake-python-styleguide` запускается
через Flake8 с полным набором WPS. ty проверяет типы. Не отключать правила и не повышать пороги
сложности ради прохождения проверки. Описание остальных инструментов и их ограничений:
[docs/QUALITY_GATES.md](docs/QUALITY_GATES.md).

Текстовые файлы используют UTF-8 и окончания строк LF. Поставляемое руководство
`docs/presentation/readme.txt` сохраняет UTF-16 с LF; для чтения есть копия `README.template.txt` в
UTF-8. Правила закреплены в `.editorconfig`, `.gitattributes` и хуке проверки окончаний строк. В VS
Code Prettier форматирует Markdown, JSON и YAML при сохранении; его настройки находятся в
`.prettierrc.json`. Python форматирует Ruff.

## Зависимости

Добавление библиотеки приложения:

```bash
uv add package-name
```

Добавление инструмента разработки:

```bash
uv add --dev package-name
```

Сохранять `pyproject.toml` и `uv.lock` одним изменением. Не редактировать lock-файл вручную.
Плановое обновление: `uv lock --upgrade`, `uv sync --locked`, затем `make check`. Точно закрепленные
инструменты обновляются через `uv add --dev tool==VERSION`. Ключи сервисов и локальные `.env` в Git
не добавляются.

Навигация по материалам приведена в [карте документации](docs/README.md). Изменения установки отражать в
`docs/SETUP.md`, изменения проверок – в `docs/QUALITY_GATES.md`. Исходники
[краткого PPP](docs/ppp/README.md), [итогового отчета (EPP)](docs/epp/README.md),
[ТЗ](docs/tz/README.md), [плана](docs/plan/README.md) и [презентации](docs/presentation/README.md)
не зависят от закрытых исходных материалов. Сгенерированные PDF, окружение и кеши в Git не добавляются.
Ограничения на экспериментальные материалы описаны в
[протоколе](docs/research/experiment-protocol.md).

## Pull request

Описать проблему, итоговое поведение и выполненные проверки. Связать изменение с Issue, если задача
уже заведена. Поддерживать изменения небольшими, чтобы их можно было проверить отдельно. Не включать
ключи, кеши и локальные настройки.

Собственные изменения кода и документации распространяются под [MIT](LICENSE). Сведения о
поставляемых материалах: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
