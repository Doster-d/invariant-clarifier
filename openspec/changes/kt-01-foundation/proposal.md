# Proposal

## Why

КТ-01 должен перевести согласованные архитектурные решения из рабочего документа в управляемые
артефакты проекта. Репозиторий пока содержит каркас пакета, поэтому до разработки ядра нужно
зафиксировать границы первого инкремента, нормативные связи и проверяемые контракты.

## What Changes

- Зафиксировать требования и SVC первого детерминированного ядра в reqstool.
- Описать контракт оценки кандидата, выбора различающего наблюдения, применения ответа, утверждения
  правила и сохранения состояния.
- Подготовить первую редакцию SAD для локального сервиса Invariant.
- Зафиксировать единый формат результата оракулов и оценки для режимов A-D.
- Уточнить SRS, ROADMAP и документацию по согласованным решениям КТ-01.
- Подготовить публикуемый каркас документации продукта на русском языке без публикации в GitHub
  Pages.
- Подготовить сообщения-ответы для Issues #2-#7 с разделением выполненных действий, доказательств и
  оставшихся проверок.

## Capabilities

### New Capabilities

- `oracle-clarification-core` – детерминированные контракты и жизненный цикл согласования спорного
  свойства.
- `oracle-evaluation-format` – общий формат генерации и оценки оракулов в режимах A-D.

### Modified Capabilities

- None.

## Impact

- Affected documentation: `docs/tz/SRS_Alekseev_DA.tex`, `ROADMAP.md`,
  `docs/research/experiment-protocol.md`, product documentation under `docs-site/`, and the first
  SAD.
- Affected requirements: `CORE_0001`-`CORE_0006` and `SVC_CORE_0001`-`SVC_CORE_0006` in reqstool.
- Affected planning artifacts: this OpenSpec change and the KT-01 issue response draft.
- No production code is implemented by this change. The deterministic core remains the KT-02
  implementation target.
- No GitHub Issues or Git remotes are modified by this change.
