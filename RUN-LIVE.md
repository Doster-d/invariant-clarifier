# RUN-LIVE: режим D на SWE-Clar

Статус: **заблокировано до настройки провайдера и решения по Harbor**.

Не запускайте эту команду с реальными материалами, пока не подтверждены границы Harbor.
Не передавайте ключ провайдера в Git, чат или журнал.

## Комплект

- Task: `SWECLAR-053`.
- Bundle: `/home/doster/SWECLAR-053-KT04`.
- Developer card: после подготовки проекции
  `/home/doster/SWECLAR-053-KT04-protected/live-projections/developer/participant/developer-card.md`.
- Agent projection:
  `/home/doster/SWECLAR-053-KT04-protected/live-projections/agent`.

## Требуемая конфигурация

Задайте значения только в локальном окружении оператора:

```bash
export IC_LLM_BASE_URL='https://provider.example/v1'
export IC_LLM_API_KEY='provided-out-of-band'  # pragma: allowlist secret
export IC_LLM_MODEL='fixed-model-id'
```

Провайдер должен поддерживать `POST /chat/completions`, bearer authentication и JSON
`response_format`.

Подготовьте каталоги с правами владельца:

```bash
install -d -m 700 /home/doster/SWECLAR-053-KT04-protected/live
install -d -m 700 /home/doster/SWECLAR-053-KT04-protected/live-projections
```

## Запуск после снятия блокеров

```bash
uv run --locked invariant-clarifier experiment \
  --bundle /home/doster/SWECLAR-053-KT04 \
  --database /home/doster/SWECLAR-053-KT04-protected/live/session.sqlite3 \
  --projection-root /home/doster/SWECLAR-053-KT04-protected/live-projections \
  --strategy D0
```

Интерфейс покажет задачу, путь к карточке, вопрос и текущие решения. Введите обычный
текст, затем выберите `accept`, `reject`, `defer` или `propose`. Клавиши: `a`, `r`, `d`, `p`.

Возобновление:

```bash
uv run --locked invariant-clarifier experiment \
  --session-id '<session-id-from-local-state>' \
  --database /home/doster/SWECLAR-053-KT04-protected/live/session.sqlite3 \
  --projection-root /home/doster/SWECLAR-053-KT04-protected/live-projections \
  --strategy D0
```

После живого запуска сохраните SQLite и журналы в защищённом хранилище. Не публикуйте
карточку, hidden RU, verifier, контрольные реализации или ответы участника.
