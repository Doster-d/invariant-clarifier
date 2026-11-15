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
