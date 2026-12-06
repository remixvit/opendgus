<div align="center">
<img src="packaging/icons/icon-512.png" width="96" alt="Логотип OpenDGUS_Ru">

# OpenDGUS_Ru

**Открытый редактор интерфейсов для дисплеев DWIN T5L / DGUS II.**

Нарисуйте экран, проверьте его в эмуляторе и соберите `DWIN_SET` для дисплея. Проект можно редактировать вручную, через встроенного ИИ-помощника или из внешнего MCP-клиента.

<img src="docs/images/editor.png" alt="Редактор OpenDGUS" width="100%">
</div>

## Что добавили в форк

| Возможность | Где она сейчас |
| --- | --- |
| **Русский текст на дисплее.** Кириллица в подписях и динамических полях `Live text`, предпросмотр и сборка шрифтов для панели. | В [публичной ветке разработки](https://github.com/remixvit/opendgus/tree/feature/cyrillic-yandex). |
| **Yandex AI Studio.** Можно подключить модели Алисы к встроенному чату редактора. Поддержка вызова инструментов зависит от модели. | В публичной ветке разработки. |
| **Удобнее сборка и загрузка.** Запоминание COM-порта и скорости, необязательное сравнение файлов, контроль стартовой страницы и настройка единиц в числовых виджетах. | В локальных сборках форка; не входят в публичный релиз. |
| **Больше возможностей для агента.** Прокрутка чата к новому сообщению, предпросмотр стрелочных часов, инструменты для HMI, сборки и контроллеров ESP. | В локальных сборках форка. |
| **Wi‑Fi-мост на ESP32.** Сетевая загрузка `DWIN_SET` в дисплей через UART и отдельное OTA-обновление самой ESP. | Проверяли на стенде; не входит в публичный релиз. |

Подробнее: [возможности форка, порядок работы и ограничения](docs/fork-guide.md).

> Ветка `main` содержит базовый OpenDGUS и эту документацию. Чтобы собрать публично доступные дополнения форка, выберите `feature/cyrillic-yandex`. Не все возможности локальных сборок опубликованы. Русский текст на дисплее не означает, что весь интерфейс редактора переведён.

## Быстрый старт

1. Создайте проект и выберите точную модель дисплея или задайте параметры вручную.
2. Добавьте страницы, элементы управления и переменные. Можно начать с [готового шаблона](docs/reference/templates.md).
3. Нажмите **Run**, чтобы проверить переходы и значения в эмуляторе. Эмулятор не запускает прошивку ESP и не заменяет проверку на панели.
4. Нажмите **Build**. В папке `build` появятся `DWIN_SET`, `manifest.json` и `vars.h`.
5. Загрузите `DWIN_SET` в дисплей по USB–UART или с microSD по инструкции для вашей модели. Перед загрузкой проверьте модель панели, объём памяти и настройки UART.

## Сборка из исходников

Нужны **Python 3.11+** и **Node.js 22+**. Пример для Windows PowerShell:

```powershell
git clone -b feature/cyrillic-yandex https://github.com/remixvit/opendgus.git
cd opendgus
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,build]"
cd app
npm ci
npm run dev
```

На Linux и macOS используйте `.venv/bin/python`. Редактор на Electron запускает Python-сервер сам. Для тестов из корня проекта: `python -m pytest` (в окружении проекта), для тестов редактора из `app`: `npm test`. Сценарий `build-release.ps1` предназначен для сборки установщика на Windows.

## Справка

- [Виджеты](docs/reference/widgets.md), [элементы DGUS II](docs/reference/dgus-controls.md), [профили дисплеев](docs/reference/displays.md).
- [Код контроллера, подсветка и заставка](docs/controllers.md), [подключение через MCP](docs/mcp.md).
- [Кириллица](https://github.com/remixvit/opendgus/blob/feature/cyrillic-yandex/docs/cyrillic-fonts.md) и [Yandex AI Studio](https://github.com/remixvit/opendgus/blob/feature/cyrillic-yandex/docs/yandex-ai-studio.md) в ветке форка.

## Лицензия и авторство

OpenDGUS_Ru основан на [оригинальном OpenDGUS](https://github.com/edward1987/opendgus). Лицензия: [GPL-3.0-or-later](LICENSE). DWIN и DGUS принадлежат их правообладателю; проект не связан с DWIN Technology.
