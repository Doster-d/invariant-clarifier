---
type: integration
description: Подключение отдельного Python-клиента к локальному MCP-серверу.
---

# Интеграция MCP

Отдельный клиент может через MCP открывать сессию, читать состояние, записывать решения
и проверять готовность к реализации. Сервис хранит состояние в SQLite. При изменении открытой
сессии клиент передает редакцию, полученную при чтении. См. [справочник MCP](../reference/mcp.md).

Команда `tui` без `--url` использует этот же контракт в своем процессе, без HTTP. Для отдельного
процесса `serve` принимает Streamable HTTP на `/mcp`. См. [параметры CLI](../reference/cli.md).

Установленный `serve` запускается без доступа к интернету и не проверяет обновления FastMCP.
Команда `tui --url` подключается к `localhost` и IP-адресам loopback без прокси. Для других
адресов настройки прокси клиента не меняются.
Имя `localhost` клиент разрешает средствами ОС. Чтобы не зависеть от разрешения имен,
укажите в URL IP-адрес, на котором слушает сервер: `127.0.0.1` или `[::1]`.

## Подключить отдельный клиент на loopback { #loopback-example }

Сначала [установите зависимости](../installation/install.md). Для запуска примера нужны два
терминала Bash в корне репозитория и свободный порт `8765`. Команды используют установленное
окружение `.venv` и синтетическую сессию.

!!! warning "Запускайте HTTP только среди доверенных процессов"
    Сервер принимает соединения только на loopback и не проверяет личность клиента.
    Не подключайте к нему рабочую базу и не передавайте `--project-root` для этого примера.
    См. [границы безопасности](../security/overview.md).

1. В первом терминале создайте каталог временной базы и запустите сервер. Дождитесь сообщения
    о прослушивании `127.0.0.1:8765`. Если порт занят, остановитесь: клиент может попасть в другой
    экземпляр сервиса.

    ```bash
    demo_dir=$(mktemp -d) && .venv/bin/invariant-clarifier serve \
      --host 127.0.0.1 --port 8765 --database "$demo_dir/state.sqlite3"
    ```

    Когда сервер начнет прослушивать порт, перейдите во второй терминал.

2. Во втором терминале откройте сессию, примите наблюдение из текущего вопроса и проверьте
    готовность. Запустите этот шаг один раз на новой базе. Пример создает прямой HTTP-транспорт
    только для этого соединения с `127.0.0.1`. Он не меняет переменные `HTTP_PROXY`,
    `HTTPS_PROXY`, `ALL_PROXY` и настройки системного прокси.

    ```bash
    .venv/bin/python - <<'PY'
    import asyncio

    import httpx2
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport

    from invariant_clarification.service import ReadinessResponse, StateResponse


    def direct_client(**options):
        options.setdefault('timeout', httpx2.Timeout(30.0, read=None))
        options['follow_redirects'] = False
        return httpx2.AsyncClient(transport=httpx2.AsyncHTTPTransport(), **options)


    async def main():
        transport = StreamableHttpTransport(
            'http://127.0.0.1:8765/mcp', httpx_client_factory=direct_client
        )
        async with Client(transport) as client:
            reply = await client.call_tool('open_project', {})
            opened = StateResponse.model_validate(reply.structured_content)
            question = opened.current_question
            assert question is not None, 'Start with a fresh demo database.'

            reply = await client.call_tool('apply_answer', {
                'answer': 'accept',
                'question_id': question.question_id,
                'expected_revision': opened.session_revision,
                'source': 'local-demo',
                'basis': 'The selected observation is valid for this example.',
            })
            updated = StateResponse.model_validate(reply.structured_content)
            assert updated.current_question is None
            assert updated.authorization is None
            assert updated.session_revision == opened.session_revision + 1

            reply = await client.call_tool('check_readiness', {})
            readiness = ReadinessResponse.model_validate(reply.structured_content)
            assert not readiness.ready and readiness.evidence_mode == 'demo'
            decision = updated.decisions[-1]
            print(f'{updated.project_id} / {updated.session_id}')
            print(f'revision: {opened.session_revision} -> {updated.session_revision}')
            print(f'decision: {decision.answer} ({decision.source})')
            print(f'ready: {readiness.ready} ({readiness.evidence_mode})')


    asyncio.run(main())
    PY
    ```

3. Сравните вывод клиента. Редакция увеличилась на один, а готовность
    по-прежнему `False`:

    ```text
    kt-02-control-scenario / kt-02-demo
    revision: 1 -> 2
    decision: accept (mcp:unverified:local-demo)
    ready: False (demo)
    ```

4. В первом терминале нажмите `Ctrl+C` и дождитесь завершения сервера. Для повторного прогона
    создайте новый временный каталог. Если снимки больше не нужны, удалите только каталог,
    созданный в этом примере и указанный в `$demo_dir`.

**Результат:** отдельный клиент сохранил решение в SQLite. Вопрос закрылся.
Правило еще не утверждено. Проверки не запускались. Сервис вернул `authorization: null`.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/terminal/mcp-response.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/terminal/mcp-response-compact.svg">

![Ответ MCP-клиента: revision 1 → 2, decision accept и ready False (demo)](../assets/media/terminal/mcp-response.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сравните строки revision и ready: решение сохранилось, а проверки еще не готовы.</figcaption>

</figure>

## После подключения { #next-steps }

- При ошибке соединения проверьте адрес `/mcp`, порт и журнал первого терминала.
- При конфликте редакции получите состояние через `open_project` с той же парой и просмотрите
  вопрос до принятия нового решения. См. [ошибки инструментов](../reference/mcp.md#tool-errors).
- Для публикации результатов проверок по файлам проекта используйте
  [доверенный Python API](../development/api-reference/index.md#native-api).
  Демонстрационный MCP-инструмент `record_prepared_checks` не выполняет такую подготовку.
