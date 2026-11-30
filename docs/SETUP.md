# Установка

## Windows

Нужны PowerShell, Git for Windows, GNU Make, uv 0.13.1 и VS Code. Python 3.12.12 установит uv.

Основной терминал в VS Code — PowerShell. Открыть новый терминал и выполнить:

```powershell
Set-Location E:\Source\coursework2026
make setup
```

`make setup` устанавливает зависимости, Git-хуки и расширения VS Code. Makefile вызывает Git Bash
для выполнения скриптов. В редакторе выбрать интерпретатор из `.venv`.

## Документы LaTeX

Для сборки презентации и PPP установите XeLaTeX. Презентации нужен шрифт
[HSE Sans](https://www.hse.ru/info/brandbook/#font). PPP нужны latexmk, Biber, biblatex и шрифты
Cambria или Tinos, Calibri или Carlito, а также DejaVu Sans Mono.

На Windows установите MiKTeX, нужные пакеты и Perl для latexmk (например,
[Strawberry Perl](https://strawberryperl.com/)). Перезапустите VS Code и терминал после установки.
Сборка ищет XeLaTeX и в стандартных каталогах MiKTeX, если его нет в PATH.
Для автономной проверки установите пакеты заранее и отключите их автоустановку в MiKTeX Console.

На Ubuntu зависимости TeX и замену шрифтов PPP можно установить так:

```bash
sudo apt-get install -y latexmk biber texlive-xetex texlive-latex-extra \
  texlive-bibtex-extra texlive-lang-cyrillic fonts-croscore fonts-crosextra-carlito fonts-dejavu-mono
```

Сборка из корня репозитория:

```powershell
make presentation
make ppp
make docs-check
```

- Презентация: `docs/presentation/build/main.pdf`, см.
  [руководство по презентации](presentation/README.md).
- PPP: `docs/ppp/build/main.pdf`, см. [руководство по PPP](ppp/README.md).
- `make docs-check`: локальные ссылки, библиография и сборка обоих PDF.

В VS Code откройте `docs/presentation/main.tex` или `docs/ppp/main.tex` и нажмите `Ctrl+Alt+B`:
LaTeX Workshop соберёт открытый документ. `Ctrl+Shift+B` по-прежнему запускает задачу сборки
презентации; для PPP также есть отдельная задача `PPP: build`. Форматтер не меняет исходник PPP.

## Linux

CI выполняет проверки на Ubuntu 24.04. Для локального запуска в Linux нужны Git, Bash, Make и
[uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
sudo apt-get install -y git make
make install
make check
```

Git Bash запускает Windows-версии инструментов. Для локального прогона именно в Linux можно
использовать WSL или контейнер. Окружения `.venv` для Windows и Linux должны быть раздельными.

Рабочие команды, зависимости и правила разработки — в [CONTRIBUTING.md](../CONTRIBUTING.md).
