# Поставляемые материалы

Лицензия [MIT](LICENSE) применяется к коду репозитория, конфигурации и документации Invariant
Clarifier. Она не изменяет права на перечисленные ниже материалы.

## HSE Beamer 2.1

Источник: предоставленный архив `LaTeX-HSE-beamer 2.1.zip`, версия 2.1, июнь 2022 года. Автор
шаблона: Данил Фёдоровых. Сведения об авторстве сохранены в исходниках.

Материалы шаблона находятся в `docs/presentation/HSE-theme/`, `examples/`, `images/`, а также в
`readme.txt` и его копии `README.template.txt` внутри проекта презентации. Текстовое содержимое
сохранено, окончания строк приведены к LF. Отдельный файл лицензии в предоставленном архиве
отсутствует. Эти материалы не перелицензируются под MIT настоящего проекта.

Логотипы и фирменные материалы НИУ ВШЭ используются в составе исходного шаблона. Сведения о
фирменном стиле и шрифтах: [брендбук НИУ ВШЭ](https://www.hse.ru/info/brandbook/). Файлы фирменных
шрифтов ВШЭ в репозитории не распространяются.

## Inter

В `docs/presentation/fonts/` находятся статические экземпляры Inter Regular и Inter Italic,
полученные из установленных переменных шрифтов при `wght=400` и `opsz=14` с помощью fontTools 4.68.0.
Они используются в кодовых примерах для совместимого с XeLaTeX встраивания в PDF.

Copyright 2016 The Inter Project Authors. Проект: <https://github.com/rsms/inter>.
Шрифты распространяются по SIL Open Font License 1.1; полный текст сохранен в
`docs/presentation/fonts/OFL.txt`. Лицензия MIT репозитория на эти файлы не распространяется.

## Font Awesome Free 7.3.1

Все используемые в презентации пиктограммы взяты из набора Classic Solid, Font Awesome Free 7.3.1.
Автор: Fonticons, Inc. Источник: [официальный выпуск 7.3.1](https://github.com/FortAwesome/Font-Awesome/releases/tag/7.3.1).
Иконки распространяются по [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

В `docs/presentation/images/icons/fontawesome/` сохранены оригинальные SVG с уведомлениями
об авторстве, файл `LICENSE.txt` и векторные PDF для XeLaTeX. В PDF изменены только формат
и цвет заливки на CMYK-цвета темы ВШЭ; геометрия пиктограмм сохранена. Авторство и лицензия
также записаны в метаданных PDF. Лицензия MIT репозитория на эти материалы не распространяется.

## OpenSpec project skills

Source: [Fission-AI/OpenSpec](https://github.com/Fission-AI/OpenSpec), release 2.4.1.
The project-scoped skills under `.agents/skills/openspec` and
`.agents/skills/openspec-*` are distributed under the MIT license stated in their front matter.

## reqstool-ai integration skills

Source: [reqstool/reqstool-ai](https://github.com/reqstool/reqstool-ai), commit
`294929494297b15939054689d20ebacb870fda50`. The files under `.agents/skills/reqstool-*` are
distributed under the Apache License 2.0. The source license is available in the upstream
repository.

The hook at `openspec/openspecui.hooks.ts` is based on the same Apache-licensed source and
contains a project-specific command pin and environment allowlist.
