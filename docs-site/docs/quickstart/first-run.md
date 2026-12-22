---
type: quickstart
description: Принять демонстрационное наблюдение, утвердить правило и проверить его сохранение.
---

# Первый запуск

Встроенный сценарий сравнивает два варианта удаления повторов. Примите результат `[1, 3]` для
входа `[1, 2, 2, 3]`, утвердите правило и проверьте, что решение сохранилось после выхода.

## Перед началом

Выполните [установку](../installation/install.md). Откройте интерактивный терминал в корне
репозитория. Оставьте его открытым до конца упражнения: в нем сохранится переменная с путем к базе.

## Откройте новую сессию { #run-demo }

1. Выберите свою оболочку. Команды создают новый временный каталог и запускают терминальный
    интерфейс (TUI) с отдельным файлом базы данных SQLite.

    === "Linux (Bash)"

        ```bash
        demo_dir=$(mktemp -d) &&
          db="$demo_dir/demo.sqlite3" &&
          uv run --locked invariant-clarifier tui --database "$db"
        ```

    === "Windows (PowerShell)"

        ```powershell
        $demoName = "invariant-demo-$([guid]::NewGuid())"
        $demoDir = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP $demoName) -ErrorAction Stop).FullName
        $db = Join-Path $demoDir "demo.sqlite3"
        uv run --locked invariant-clarifier tui --database "$db"
        ```

    **Результат:** TUI открывает новую сессию. Сравните кандидатов и наблюдения на экране.

2. Найдите `C1` и `C2` в `Candidates`. Сверьте результаты для входа `[1, 2, 2, 3]` в `Observations`:

    | Результат | Строка на экране | Как его оценивают кандидаты |
    | --------- | ---------------- | -------------------------- |
    | `[1, 2, 3]` | `Verdicts: C1=P, C2=F` | `C1` оставляет один экземпляр каждого значения. |
    | `[1, 3]` | `Verdicts: C1=F, C2=P` | `C2` удаляет все экземпляры повторяющихся значений. |

3. Проверьте, что `Question` показывает результат `[1, 3]` в составе наблюдения и вердикты
    `C1=F, C2=P`. Оба наблюдения одинаково разделяют кандидатов. Сервис выбирает более короткое
    представление – с результатом `[1, 3]`.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/open-comparison.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/open-comparison-compact.svg">

![Две активные трактовки и два результата с разными вердиктами](../assets/media/tui/open-comparison.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сравните строки Verdicts для [1, 2, 3] и [1, 3] в Observations.</figcaption>

</figure>

## Утвердите правило и откройте сессию повторно { #approve-and-reopen }

1. Нажмите `a` (**Accept**). В `Candidates` кандидат `C1` получит статус `[excluded]`, а `C2`
    останется `[active]`. Вопрос сменится на `Question: resolved`.
2. Нажмите `p` (**Approve**). Проверьте, что `C2` получил статус `[selected]`. Прокрутите область
    вывода до `Decisions` и `Artifacts`. Найдите `Decisions: accept`, `approved_rule: committed`
    и `Approved rule revision: 2`.

<figure markdown="span" class="doc-capture" id="approved-example">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/tui/approve-rule.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/tui/approve-rule-compact.svg">

![В Decisions виден ответ accept, а Approved rule revision равна 2](../assets/media/tui/approve-rule.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сверьте ответ в Decisions и редакцию утвержденного правила в Artifacts.</figcaption>

</figure>

### Откройте сохраненную сессию { #reopen-demo }

1. Нажмите `q` для выхода. В том же терминале запустите приложение с тем же файлом базы:

    ```bash
    uv run --locked invariant-clarifier tui --database "$db"
    ```

2. **Результат повторного запуска:** на экране видны `Question: resolved` и `Decisions: accept`.
    Сверьте `Approved rule revision: 2` и нажмите `q` для выхода.

**Результат:** правило `C2` и ответ восстановлены из SQLite. Панель `Readiness` показывает
`Readiness: blocked (evidence mode: demo)`. Утверждение не записывает результаты проверок
и не выдает разрешение на реализацию. В `Artifacts` поэтому нет строки `Authorization revision:`.

## Другие ответы и пределы демонстрации { #limits }

Для каждой независимой ветви повторите [запуск в новом каталоге](#run-demo).

- `d` (**Defer**) сохраняет `Decisions: defer` и оставляет вопрос открытым. Ответ можно дать после
  повторного запуска с той же базой.
- `r` (**Reject**) закрывает вопрос и оставляет активным `C1`. Затем можно нажать `p`, чтобы
  утвердить `C1`.
- `n` (**Propose**) копирует первого активного кандидата и закрывает вопрос при успешной записи.
  Чтобы предложить собственное правило, [подключите внешний клиент](../integrations/mcp.md).

Для этого упражнения не нужна языковая модель. Не передавайте `--url` или `--project-root`.
Демонстрационные правила сравнивают заранее заданные списки. Приложение не запускает код
удаления повторов или pytest.

Далее: [работа с сессией](../usage/session.md), [ответы и утверждение](../usage/decisions.md),
[параметры команд терминала](../reference/cli.md). Если результат отличается, откройте
[диагностику](../troubleshooting/common.md).
