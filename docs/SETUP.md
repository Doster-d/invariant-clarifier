# Среда разработки и сборка документов

Подготовьте окружение из рабочей копии. Для первого запуска продукта используйте
[быстрый старт](../docs-site/docs/quickstart/first-run.md).

## Linux

1. Установите Git, Bash, GNU Make и [uv 0.14.0](https://docs.astral.sh/uv/getting-started/installation/).
   CI выполняет полный набор проверок на Ubuntu 24.04.
2. Откройте корень рабочей копии и выполните `make install`. Команда синхронизирует окружение
   по `uv.lock` и устанавливает Git-хуки.
3. Проверьте окружение по [руководству разработчика](../docs-site/docs/development/getting-started.md).
   Для интеграционных проверок понадобятся дополнительные [инструменты спецификаций](#инструменты-спецификаций).

Совместимость готовых пакетов на CPython 3.12–3.14 и условия сборки `caio`
описаны в [системных требованиях](../docs-site/docs/installation/requirements.md).

## Windows

1. На Windows x86-64 установите PowerShell, Git for Windows, GNU Make, uv 0.14.0 и VS Code.

2. В терминале PowerShell откройте корень рабочей копии и выполните:

    ```powershell
    make setup
    ```

3. Выберите интерпретатор из `.venv` в VS Code. `make setup` синхронизирует зависимости,
   устанавливает Git-хуки и добавляет расширения VS Code. Makefile вызывает Git Bash,
   который запускает Windows-версии инструментов.

**Результат:** окружение использует Python 3.12.12 из `.python-version`. Для отдельного
запуска под Linux используйте WSL или контейнер. Для Windows и Linux нужны разные `.venv`.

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

`make docs-check` проверяет ссылки и библиографию, а также собирает PPP, EPP, презентацию,
план и техническое задание. Workflow [Quality gates](../.github/workflows/quality.yml)
устанавливает инструменты TeX и Mermaid CLI и запускает эту команду в отдельном задании.
Для сайта используется [отдельная сборка](../docs-site/docs/development/documentation.md).

## Синхронизация с GitLab

Необязательная синхронизация текущей ветки с GitLab:

```powershell
make sync-gitlab
```

Команда использует remote `gitlab`. Если remote не настроен или сервер недоступен, команда выводит
предупреждение и завершается без ошибки.
После `make hooks` передача refspecs (веток, тегов и удалений) в remote `gitlab` запускается
в фоне при push в GitHub, если настроен этот remote и завершились локальные проверки.
Синхронизация может завершиться до ответа GitHub и не блокирует основной push.
Если `core.hooksPath` настроен глобально и локальный путь не задан, команда активирует
локальный каталог хуков только для текущего репозитория.

## Сборка из редактора

В VS Code откройте нужный исходник: `docs/ppp/PPP_Alekseev_DA.tex`, `docs/epp/EPP_Alekseev_DA.tex`,
`docs/tz/SRS_Alekseev_DA.tex`, `docs/plan/Individual_Project_Plan_Alekseev_DA.tex` или
`docs/presentation/main.tex`. Нажмите `Ctrl+Alt+B`, чтобы собрать открытый документ.
`Ctrl+Shift+B` запускает сборку презентации.

## Инструменты спецификаций

Установите закрепленные версии для разработки. Пример для Bash на Linux x86-64
использует версию OpenSpec и контрольную сумму из
[настроек CI](../.github/workflows/quality.yml). Выполните команды из корня репозитория.

```bash
archive="${TMPDIR:-/tmp}/openspec-linux-x64.tar.gz"
curl -fsSL --retry 3 -o "$archive" \
  'https://github.com/Fission-AI/OpenSpec/releases/download/v2.4.1/openspec-linux-x64.tar.gz'
checksum='2eda46e7945b2cd046012e51077884f9f70d769ffc11caba5b29b408c2e2a1c0' # pragma: allowlist secret
printf '%s  %s\n' "$checksum" "$archive" |
  sha256sum --check && \
  mkdir -p "$HOME/.local/bin" && \
  tar -xzf "$archive" -C "$HOME/.local/bin" openspec && \
  chmod 0755 "$HOME/.local/bin/openspec" || exit 1
uv tool install --python 3.13 reqstool==1.1.0
uv tool install --python 3.13 'biz-dfch-specmgr[cli,mcp]==0.40.0'
export PATH="$HOME/.local/bin:$PATH"
```

Если uv устанавливает утилиты в другой каталог, добавьте его в `PATH`. Выполните `make spec-check`.

**Результат:** команда проверяет структуру артефактов OpenSpec и Reqstool.
Проверки интеграций с Reqstool и SpecMgr используют те же версии CLI. Перед полным
прогоном `make test` установите обе утилиты. Для встроенной демонстрации они не требуются.

Навыки OpenSpec и reqstool-ai находятся в `.agents/skills/`. Конфигурация проекта –
в [`.reqstool-ai.yaml`](../.reqstool-ai.yaml) и [`openspec/config.yaml`](../openspec/config.yaml).
Серверы MCP для инструментов разработки и их версии указаны в [`.mcp.json`](../.mcp.json).

Дальше: [тестирование](../docs-site/docs/development/testing.md),
[проверки качества](QUALITY_GATES.md) и [участие в разработке](../CONTRIBUTING.md).
