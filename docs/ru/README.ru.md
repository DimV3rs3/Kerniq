# Kerniq 0.2.1

Язык: [English](../../README.md) | **Русский**

Kerniq — локальная платформа для AI-агентов. Один процесс берёт задачу,
обращается к модели, выполняет запрошенные моделью инструменты и сохраняет
сессию. Тот же цикл используется командной строкой, Web UI и MCP-сервером.
Провайдер модели и плагин — это адаптер, а не вторая копия цикла.

Файловые инструменты имеют доступ только к заданному рабочему каталогу
(workspace). Модель видит `./workspace` и `./attachments`, но не реальные
пути на диске — на Linux, Windows и macOS, включая выключенный серверный
режим. `run_command` не является песочницей ОС: по умолчанию он не может
использовать sudo,inspect хоста или выходить за эти каталоги.

## Что делает Kerniq

- Выполняет задачу через локальную или внешнюю модель. Встроенные провайдеры:
  LM Studio, Ollama, OpenAI, Grok, Anthropic, Gemini, Groq, Mistral, DeepSeek,
  OpenRouter и Claude Code CLI. `mock` — офлайн-провайдер для тестов.
- Использует одно общее хранилище настроек для CLI и Web UI: настройки
  агента, API, промпта, чата и интерфейса — в `state/settings.json`, значения
  инструментов — в `state/tools.json`, значения плагинов — в `state/plugins.json`.
- Поставляет наборы инструментов для файлов, командной оболочки, веба и плана.
  Актуальный список — `kerniq tools list`.
- Разделяет режимы Plan и Act. У каждого режима свой план.
- Загружает плагины из каталогов в `plugins/`. Каталог по умолчанию пуст:
  CLI и MCP работают без плагинов. Базовый набор (Web UI, Context Compact,
  Plugin Manager, Skill Manager) лежит в `optional/base/` и копируется в
  `plugins/` только если это выбрано при установке. Плагины независимы:
  отказ от одного не ломает остальные и не ломает ядро.
- Поддерживает серверный режим: один процесс Kerniq обслуживает все браузеры,
  у каждого браузера свои чаты и свой workspace. MySQL необязателен.

## Установка и запуск

Kerniq требует Python 3.11 или новее, без верхней границы. 3.14 и следующие тоже подходят. Поддерживаются Windows 10 и 11,
актуальные Linux и macOS. Windows 7 и 8 не поддерживаются.

Установщики в `scripts/`. Они не запрашивают права администратора и не
ставят пакеты в системный Python. Создаётся `.venv` проекта.

| Файл | Назначение |
|------|------------|
| `scripts/install.bat`, `scripts/install.ps1` | Установка в Windows |
| `scripts/install.sh` | Установка в Linux и macOS. В Linux терминал ещё спрашивает серверный режим. Enter — это нет. |
| `scripts/web_install.sh`, `scripts/web_install.ps1` | Клонируют репозиторий в выбранную папку и запускают установщик |
| `scripts/kerniq-ui.bat`, `scripts/kerniq-ui.vbs` | Запуск Web UI в Windows без консоли |
| `scripts/kerniq-ui.sh` | Запуск Web UI в Linux и macOS |
| `scripts/uninstall.*` | Удаление установки |

```bat
scripts\install.bat A
```

```bash
bash scripts/install.sh A
```

При установке три варианта:

- **A** — CLI, MCP и четыре базовых плагина;
- **B** — выборочно (`KERNIQ_PLUGINS=web_ui,skill_manager` или вопрос в терминале);
- **C** — только CLI и MCP.

Без терминала и без `KERNIQ_INSTALL_OPTION` выбирается **C**. Позже базовый
набор ставится локально, без сети: `python -m Kerniq plugins install-defaults`.

В терминале вопросы идут до основной установки, в таком порядке:

1. Базовые плагины (A, B или C).
2. База для настроек. Это не обязательно. Enter оставляет JSON-файлы.
   Согласие только ищет SQLite, MySQL или PostgreSQL и спрашивает, как
   подключиться.
3. Только Linux: ставить ли сразу серверный режим. Рекомендации нет.
   Enter означает нет. Windows и macOS этот вопрос не задают.

Дальше создаётся `.venv`, выполняется `pip install -e .` и копируются
выбранные плагины. Подключение к базе, если на него согласились, идёт после
установки пакетов.

## Установщики из интернета

В GitHub Releases лежат короткие установщики без исходников. Они клонируют
`https://github.com/DimV3rs3/Kerniq.git` в папку, которую назовёт пользователь,
и запускают обычный установщик.

| Файл | Система |
|------|---------|
| `Kerniq-Setup-Windows.msi` | Windows, только веб-установщик. Нужен Git for Windows. |
| `Kerniq-Setup-Linux.run` | Linux: `bash Kerniq-Setup-Linux.run` |
| `kerniq-setup_0.1.12_all.deb` | Ставит команду `kerniq-setup` и сам репозиторий не клонирует. |
| `Kerniq-Setup-macOS.command` | macOS, скрипт для Terminal, не нотаризованный pkg. |

Подпись делается на своём компьютере, не в этом дереве. `scripts/packaging/sign_release.sh`
пишет `SHA256SUMS` и, если у `gpg` уже есть секретный ключ, `SHA256SUMS.asc`.
MSI подписывается своим сертификатом: `signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a Kerniq-Setup-Windows.msi`.
Без этой подписи SmartScreen пишет, что издатель неизвестен. Подпись macOS
(`codesign`, `notarytool`) возможна только на Mac.

Релиз: GitHub → Releases → Draft a new release → тег `v0.2.1` → загрузить
четыре установщика, `SHA256SUMS` и `SHA256SUMS.asc`. Проверка:
`sha256sum -c SHA256SUMS` и `gpg --verify SHA256SUMS.asc SHA256SUMS`.

Платформенные настройки — `state/platform.toml`. Каталога `config/` нет.

Если Python 3.11+ нет в `PATH`, `install.sh` скачивает приватную сборку в
`.kerniq/runtime` (нужны `curl` и `tar`). `sudo ./install.sh` не нужен и
проблему externally-managed-environment не решает.

Ручная установка:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

Необязательные extras: `dev` (pytest, ruff, mypy), `mysql` (PyMySQL). MCP входит в ядро.

## Команды

`kerniq` и `python -m Kerniq` — одна и та же программа после установки.
Полный список флагов — в [docs/cli.md](../cli.md).

| Команда | Что делает |
|---------|------------|
| `kerniq doctor` | Проверяет конфигурацию, extras и доступность LM Studio |
| `kerniq run --task "..." --provider mock` | Выполняет одну задачу агента |
| `kerniq models list` | Список провайдеров и моделей |
| `kerniq tools list` | Инструменты, доступные агенту |
| `kerniq plugins list` | Найденные плагины |
| `kerniq plugins install-defaults` | Устанавливает стандартный набор плагинов |
| `kerniq plugins install REPO` | Устанавливает плагин из GitHub или папки |
| `kerniq plugins remove NAME` | Удаляет установленный плагин |
| `kerniq plugins updates` | Показывает плагины с более новой версией |
| `kerniq plugins ui` | Запускает Web UI |
| `kerniq repair` | Диагностцика и восстановление установки без потери данных |
| `kerniq settings show` | Показывает общие настройки |
| `kerniq sessions list` | Сессии, записанные `kerniq run` |
| `kerniq server show` | Адрес серверного режима, хранилище, API-ключ |
| `kerniq mcp serve` | Отдаёт разрешённые инструменты по stdio |
| `pytest tests/ -v` | Стандартный набор тестов |

## Плагины

Плагин — это один каталог. Kerniq обнаруживает `plugins/<name>/manifest.toml`
и `main.py`. Плагин не импортируется по имени. Инструменты плагина остаются
внутри него и не добавляются в список команд агента, если в его
`manifest.toml` не указано:

```toml
[tools]
expose_to_agent = true
```

Каждый плагин объявляет совместимую версию ядра через `kerniq_version`.
Несовместимый плагин остаётся установленным, но не загружается; ядро при этом
работает и объясняет причину. Проверка реализована в
`src/Kerniq/plugins/compatibility.py`.

## Безопасность

Рабочее окружение `.kerniq-view` — это три символические ссылки
(`workspace`, `attachments`, `downloads`), а не копии файлов. Все файловые
инструменты используют один механизм разрешения путей, поэтому проводник,
редактор и MCP-инструменты видят один и тот же файл. Внешние абсолютные пути
маскируются как `[outside]`, когда свобода хоста выключена.

Подробности: [docs/architecture/security.md](../architecture/security.md).

## Лицензия

MIT. См. [LICENSE](../../LICENSE).