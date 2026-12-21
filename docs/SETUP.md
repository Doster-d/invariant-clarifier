# Установка

## Платформы Python

Для CPython 3.12–3.14 см. [системные требования](../docs-site/docs/installation/requirements.md).
Таблица на этой странице описывает только пакеты `cel-expr-python`.

Для установки без сборки `caio` на Linux x86-64 или ARM64 используйте glibc 2.34 или новее,
например Ubuntu 24.04. При более старой glibc в пределах совместимости `cel-expr-python`
и на macOS x86-64 нужна сборка `caio` из исходников. Для нее нужны Rust 1.85 или новее и Cargo.
Сборка на этих платформах не проверена.

Для Linux с musl в `uv.lock` нет подходящего пакета или архива исходников `cel-expr-python`.
Используйте среду с glibc, например контейнер Ubuntu 24.04.

## Windows

На Windows x86-64 нужны PowerShell, Git for Windows, GNU Make, uv 0.13.1 и VS Code.
Python 3.12.12 установит uv.

Откройте в VS Code терминал PowerShell и выполните (вы должны быть в корне):

```powershell
make setup
```

`make setup` устанавливает зависимости, Git-хуки и расширения VS Code. Makefile вызывает Git Bash
для выполнения скриптов. В редакторе выбрать интерпретатор из `.venv`.

## Документы LaTeX

Для сборки документов установите XeLaTeX. Для `make presentation` нужен шрифт
[HSE Sans](https://www.hse.ru/info/brandbook/#font). Если его нет, `make docs-check` собирает
проверочную копию с Carlito в `docs/presentation/build/main-check.pdf`.
Для PPP, EPP и ТЗ нужны latexmk и Cambria или Tinos. Для индивидуального плана нужен Tinos для
кириллицы. Aptos используется как основной шрифт при его наличии.

На Windows установите MiKTeX, нужные пакеты и Perl для latexmk (например,
[Strawberry Perl](https://strawberryperl.com/)). Перезапустите VS Code и терминал после установки.
Сборка ищет XeLaTeX и в стандартных каталогах MiKTeX, если его нет в PATH. Для автономной проверки
установите пакеты заранее и отключите их автоустановку в MiKTeX Console.

На Ubuntu зависимости TeX и замену шрифтов можно установить так:

```bash
sudo apt-get install -y latexmk biber plantuml librsvg2-bin \
  texlive-xetex texlive-latex-extra texlive-bibtex-extra texlive-lang-cyrillic \
  fonts-croscore fonts-crosextra-carlito fonts-dejavu-mono
```

Для схем ТЗ установите Node.js 22.13.0 или новее, npm и Chrome или Chromium.
Из корня репозитория установите Mermaid CLI по зафиксированным версиям:

```bash
npm ci --prefix scripts/mermaid --ignore-scripts
```

Сборка использует локальный `mmdc` из `scripts/mermaid/node_modules/.bin`.
Если браузер не найден, укажите путь к нему в `PUPPETEER_EXECUTABLE_PATH`.

Сборка из корня репозитория:

```powershell
make presentation
make ppp
make epp
make srs
make plan
make docs-check
```

- Презентация: `docs/presentation/build/main.pdf`, см.
  [руководство по презентации](presentation/README.md).
- Краткий PPP: `docs/ppp/build/PPP_Alekseev_DA.pdf`, см. [руководство по PPP](ppp/README.md).
- Итоговый отчет (EPP): `docs/epp/build/EPP_Alekseev_DA.pdf`, см.
  [руководство по EPP](epp/README.md).
- Техническое задание: `docs/tz/build/SRS_Alekseev_DA.pdf`.
- Индивидуальный план: `docs/plan/build/Individual_Project_Plan_Alekseev_DA.pdf`.
`make docs-check` проверяет локальные ссылки и библиографию, а также собирает PPP, EPP, презентацию,
план и техническое задание.

Workflow `quality.yml` автоматически устанавливает TeX toolchain и Mermaid CLI, затем выполняет
`make docs-check` в отдельной job. Ошибка сборки любого документа блокирует проверку workflow.

Необязательная синхронизация текущей ветки с GitLab:

```powershell
make sync-gitlab
```

Команда использует remote `gitlab`. Если remote не настроен или сервер недоступен, команда выводит
предупреждение и завершается без ошибки.
После `make hooks` локальные проверки `pre-push` запускают передачу тех же refspecs (ветки, теги
и удаления) в remote `gitlab` в фоне. Если для Git настроен общий `core.hooksPath`, команда
активирует локальный каталог хуков только для этого репозитория. Синхронизация не блокирует
основной push, но может завершиться до отказа GitHub. Если remote не настроен или синхронизация
завершилась ошибкой, исходный push не отменяется. Для ручного запуска остаётся команда
`make sync-gitlab`.

В VS Code откройте нужный исходник: `docs/ppp/PPP_Alekseev_DA.tex`, `docs/epp/EPP_Alekseev_DA.tex`,
`docs/tz/SRS_Alekseev_DA.tex`, `docs/plan/Individual_Project_Plan_Alekseev_DA.tex` или
`docs/presentation/main.tex`. Нажмите `Ctrl+Alt+B`, чтобы собрать открытый документ.
`Ctrl+Shift+B` по-прежнему запускает сборку презентации.

## Linux

CI выполняет проверки на Ubuntu 24.04. Для локального запуска в Linux нужны Git, Bash, Make и
[uv 0.13.1](https://docs.astral.sh/uv/getting-started/installation/).

```bash
sudo apt-get install -y git make
make install
make check
```

Git Bash запускает Windows-версии инструментов. Для локального прогона именно в Linux можно
использовать WSL или контейнер. Окружения `.venv` для Windows и Linux должны быть раздельными.

## Проверка КТ-2

После установки окружения выполните:

```bash
make test
```

Команда запускает модульные тесты из `tests/unit/` и интеграционные тесты из
`tests/integration/` через coverage.py. Проверка требует покрытие ветвей не ниже 90%.
Property-based тесты используют Hypothesis.

Для полного набора локальных проверок выполните:

```bash
make check-local
```

Отдельные группы можно запускать напрямую:

```bash
uv run --locked pytest tests/unit
uv run --locked pytest tests/integration
```

## Инструменты спецификаций

Для локальной работы с требованиями и изменениями установите закреплённые версии:

```bash
archive="${TMPDIR:-/tmp}/openspec-linux-x64.tar.gz"
curl -fsSL --retry 3 -o "$archive" \
  'https://github.com/Fission-AI/OpenSpec/releases/download/v2.4.1/openspec-linux-x64.tar.gz'
checksum='2eda46e7945b2cd046012e51077884f9f70d769ffc11caba5b29b408c2e2a1c0' # pragma: allowlist secret
printf '%s  %s\n' "$checksum" "$archive" |
  sha256sum --check
mkdir -p "$HOME/.local/bin"
tar -xzf "$archive" -C "$HOME/.local/bin" openspec
chmod 0755 "$HOME/.local/bin/openspec"
uv tool install --python 3.13 reqstool==1.1.0
uv tool install --python 3.13 'biz-dfch-specmgr[cli,mcp]==0.40.0'
make spec-check
```

Тесты интеграций с Reqstool и SpecMgr используют эти версии CLI. Установите
их перед полным прогоном `make test` или `make check`. Добавьте каталог
исполняемых файлов в `PATH` текущей оболочки.

`make spec-check` проверяет структуру OpenSpec и Reqstool. `make spec-completeness` требует полного
статуса требований и SVC и запускается после реализации и фактического ручного прогона.

OpenSpec and reqstool-ai public skills are in `.agents/skills/`. Project configuration is in
`.reqstool-ai.yaml` and `openspec/config.yaml`. The project MCP entries use pinned package
versions and are in `.mcp.json`.

Рабочие команды, зависимости и правила разработки – в [CONTRIBUTING.md](../CONTRIBUTING.md).
