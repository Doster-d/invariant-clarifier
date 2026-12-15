---
type: developer-guide
description: Локальная среда, команды и границы текущего каркаса.
---

# Начало разработки

## Рабочее дерево

Изменения выполняются в отдельной ветке. Пользовательское изменение `docs/internal` не входит в
публикуемую документацию и не должно сбрасываться или коммититься в составе этой работы.

## Основные команды

```bash
make install
make format
make check-local
make spec-check
make docs-check
```

Используйте `make format` перед проверками. Для документации проекта применяйте команды из
`CONTRIBUTING.md` и `docs/SETUP.md`.

## Следующий инкремент

Контракт ядра и сценарий находятся в
[`docs/architecture/`](https://github.com/Doster-d/invariant-clarifier/tree/main/docs/architecture).
Реализация относится к следующему этапу разработки.
