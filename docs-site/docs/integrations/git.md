---
type: integration
description: Привязка квитанции и управляемых файлов к локальному коммиту Git.
---

# Git

Git хранит коммит с проверенной проекцией результатов. SQLite хранит состояние
сессии и журнал публикации. В `demo` в коммит попадает управляемая проекция.
В `native` сервис добавляет к ней изменившиеся файлы из утвержденного набора.
Без рабочей копии Git сервис сохраняет демонстрационное состояние в SQLite.
Публикация `native` требует рабочей копии.

## Данные публикации { #publication-data }

| Данные | Роль |
| --- | --- |
| Исходный коммит, текущая редакция сессии, квитанция | Связывают операцию с проверенным исходным состоянием. |
| `NativeArtifactEdit` для каждого проверенного файла | Задает канонический относительный путь и точные байты `before` и `after`. Неизменившиеся файлы тоже проверяются. |
| `.invariant-clarification/artifacts/current.json` | Указывает на текущие управляемые записи. |
| `.invariant-clarification/artifacts/revisions/<revision>/` | Содержит `requirement.json`, `verification.json`, `change.json`, `decision.json` и `authorization.json` для редакции. |
| `artifact_results[].commit_id`, `artifact_results[].changed_paths` | Позволяют проверить коммит и список путей после записи. |

Сервис сохраняет намерение записи, затем создает и проверяет Git-коммит,
после чего завершает запись состояния в SQLite. При повторном открытии сервис
проверяет сохраненную привязку. Несогласованное состояние блокирует разрешение на реализацию.
Проверки `get_state` и `check_readiness` обнаруживают расхождение Git-привязки
без перезапуска.

## Сверить коммит и файлы { #commit-example }

После публикации запустите команду в корне рабочей копии, которую передали сервису:

```bash
git show --format='commit %h%nparent %p%n%s' --name-status HEAD -- \
  checks requirements.yml software_verification_cases.yml \
  .invariant-clarification/artifacts/current.json
```

Для [синтетического примера](../guides/git-workspace.md#native-workspace-example)
результат показывает сокращенные ID коммита и его родителя. В выбранных путях
Git перечисляет новые файлы со статусом `A`. Неизмененный
`software_verification_cases.yml` в вывод не попал.

<figure markdown="span" class="doc-capture">

<!-- rumdl-disable MD033 -->
<a class="glightbox" data-type="image" href="../assets/media/terminal/git-commit.svg">
<picture markdown="span">
<source media="(max-width: 40em)" srcset="../assets/media/terminal/git-commit-compact.svg">

![Локальный коммит, его родитель и новые файлы в выбранных путях](../assets/media/terminal/git-commit.svg){ .off-glb }

</picture>
</a>
<!-- rumdl-enable MD033 -->

<!-- rumdl-disable-next-line MD033 -->
<figcaption>Сверьте commit с началом commit_id в ответе сервиса.</figcaption>

</figure>

Чтобы увидеть все изменившиеся файлы, повторите `git show --name-status HEAD`
без списка путей. Сравните их с `changed_paths` в ответе сервиса.

## Ошибки и ограничения { #limits }

- Используйте Git с поддержкой `check-attr --source`. Публикацию могут
  заблокировать активный `fsmonitor`, фильтры, действующие на проверяемые пути,
  и хуки публикации. Подготовьте отдельную рабочую копию с подходящей политикой.
- Изменение `HEAD`, расхождение одобренного файла с индексом или рабочим деревом,
  ссылки, вложенные рабочие деревья и пересечение с метаданными блокируют
  нативную запись. Посторонние пути не входят в область публикации.
- В `native` управляемые JSON содержат идентификаторы, ссылки и контрольные суммы.
  Утвержденный файл CEL может сам содержать формулировку правила и войти в коммит.
  Проверьте разрешение на раскрытие каждого записываемого файла.
- Коммит подтверждает привязку к проверенным байтам. Он не подтверждает
  полноту требований, корректность правила или происхождение внешнего прогона.
  Сервис не выполняет `git push`.

Пример с исходным коммитом, правками в индексе, SQLite и повторным открытием
приведен в [руководстве по Git](../guides/git-workspace.md#native-workspace-example).
При незавершенной записи следуйте
[порядку восстановления](../guides/git-workspace.md#publication-errors).
