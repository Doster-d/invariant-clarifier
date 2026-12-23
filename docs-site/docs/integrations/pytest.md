---
type: integration
description: Классификация прохождения, ожидаемого несовпадения и ошибок во внешнем pytest.
---

# pytest

Внешний процесс pytest исполняет тесты Python. `PreparationPlugin` сопоставляет
отчеты о запуске с заранее объявленными `ExpectedCheck` и сигналами оракула CEL.
В окружении разработки закреплен [pytest 9.2.0](https://pypi.org/project/pytest/9.2.0/).

## Запустить объявленные узлы { #run }

1. Составьте манифест точных уникальных node ID. Для проверки CEL задайте
    `mismatch_id`. Согласуйте его с ID, с которым обертка передает результат
    `evaluate_candidate` в `require_oracle_match`.
2. В отдельном однопроцессном окружении передайте свежий `PreparationPlugin`
    в `pytest.main(..., plugins=[plugin])`. Отключите автоматическую загрузку
    сторонних плагинов. Для прямого запуска сохраните результат
    `plugin.evidence(exit_code)`. В потоке `native` плагин и его свидетельство
    предоставляет `observe_native_run`.
3. Проверьте `ready`, `nodes`, `issues`, `exit_code` и `collected_node_ids`.
    Для каждой обязательной нативной проверки проверьте связь со сценарием из Reqstool.

## Как различить исходы { #outcomes }

| Исход | Условия |
| --- | --- |
| `passed` | Фазы `setup`, `call`, `teardown` прошли. Если задан ID оракула, плагин получил `P` с этим ID в `call`. |
| `expected_mismatch` | `setup` и `teardown` прошли. В `call` обертка сообщила определенный `F` с совпадающим `mismatch_id` через `OracleMismatch`. |
| `blocked` | Есть ошибка, пропуск, `xfail`, несовпадение ID либо отсутствует нужный сигнал. `NA`, `U` и `ERROR` не подтверждают результат проверки. |

Для полностью подготовленного прогона без несовпадений внутренний pytest
возвращает `0`. При наличии ожидаемого несовпадения он возвращает `1`.
Код `1` сам по себе не подтверждает несовпадение. Например, обычный
`AssertionError` с текстом `SVC-result` дает `phase_failed` в `call`.
Ошибка коллекции дает `collection_failed`, а пропущенный ожидаемый узел –
`not_collected`. Исправьте причину из `issues` и повторите весь выбранный прогон.

Узел без `mismatch_id` может пройти как обычный тест в общем плагине. Для
привязки проверки к сценарию Reqstool в режиме `native` нужен определенный сигнал
CEL от заявленного оракула.
Плагин поддерживает штатные функции и отчеты pytest в одном процессе.
`unittest`, subtests, нестандартные жизненные циклы и произвольные сторонние
плагины не поддерживаются. Плагин не обеспечивает изоляцию и не подтверждает
происхождение процесса.

## Пример: несовпадение, прохождение и ошибка { #classification-example }

1. Из корня репозитория с окружением разработки выполните:

    ```bash
    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --locked pytest -q -p no:cacheprovider \
      --basetemp "$(mktemp -d)" \
      tests/integration/test_atdd_preparation.py::test_manifest_accepts_red_then_green \
      tests/integration/test_atdd_preparation.py::test_unusable_tests_block_expected_red \
      tests/integration/test_atdd_preparation.py::test_import_failure_and_missing_node_block
    ```

2. Сверьте результат команды: `3 passed`. Каждый тест запускает отдельный
    pytest в каталоге фикстуры `target` с файлами `pytest.ini`, `result.py`
    и `test_acceptance.py`. В первом тесте узел `test_acceptance.py::test_oracle`
    с `mismatch_id='SVC-result'` проверяет `result == 2`. При `result = 1`
    ожидаются код `1`, `F` и `expected_mismatch`. После замены на `result = 2`
    ожидаются код `0`, `P` и `passed`. В обоих внутренних прогонах `ready=True`.

3. Во втором тесте обычное исключение в `call`, ошибки фаз, пропуск, `xfail`
    и неопределенные результаты оракула дают `blocked` и `ready=False`.
    Третий тест добавляет `test_broken.py` с отсутствующим импортом и
    проверяет `collection_failed` и `not_collected`. `3 passed` означает, что
    внешние тесты подтвердили все эти различия.

### Один код выхода, разные исходы { #recorded-outcomes }

Отчет ниже сравнивает два прогона одних и тех же узлов из
[примера публикации](../guides/git-workspace.md#native-workspace-example).
Чтобы повторить прогоны, выполните
[команду обновления снимков вывода](../development/documentation.md#screenshots).
В первом прогоне исходная функция вернула результат. Оракул вернул `F` для
одного узла, и плагин присвоил ему `expected_mismatch`. Другой узел получил `passed`.
Во втором прогоне функция в отдельной копии выбросила `RuntimeError` вместо
возврата результата. Обе проверки получили `blocked`.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/terminal/pytest-outcomes.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/terminal/pytest-outcomes-compact.svg">

![Два прогона с exit_code 1. Первый ready True, второй ready False с phase_failed.](../assets/media/terminal/pytest-outcomes.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сводка реальных прогонов. Сравните ready и issues при одинаковом exit_code.</figcaption>

</figure>

При `phase_failed` исправьте причину ошибки и повторите выбранный прогон.

См. [вердикты CEL](cel.md#verdicts) и
[подготовку квитанции](../guides/prepare-checks.md#procedure).
