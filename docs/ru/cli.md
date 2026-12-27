# Справочник команд CLI

Язык: [English](../cli.md) | **Русский**

Точка входа консоли — `kerniq`. После установки в editable-режиме те же
команды доступны как `python -m Kerniq ...`. Запустите `kerniq` или
`kerniq --help`, чтобы вывести список команд. `kerniq --version` печатает
версию и завершается.

Команды ниже — те, которые CLI действительно принимает. Значения, принадлежащие
плагину или инструменту, проверяются по схеме этого компонента перед записью.
Отклонённое значение не сохраняется.

## Общие переменные окружения

| Переменная | Действие |
|------------|----------|
| `KERNIQ_SERVER` | Адрес удалённого Web UI, то же что `run --server`. |
| `KERNIQ_API_KEY` | API-ключ для этого удалённого адреса, то же что `run --api-key`. |
| `KERNIQ_ROOT` | Папка проекта; используется, когда обнаружение плагинов не находит `plugins/`. |
| `KERNIQ_NO_AUTO_UPDATE` | `1`, `true` или `yes` пропускает проверку релиза, которая выполняется перед большинством команд. |
| `GITHUB_TOKEN` или `GH_TOKEN` | Повышает лимит GitHub для `kerniq update` и поиска плагинов. |

`uninstall`, `remove`, `update`, `upgrade`, `server`, `--help` и `--version` никогда
не выполняют автообновление. Остальные команды могут применить более новый
релиз GitHub и перезапустить себя. Настройки и `state/` сохраняются.

---

## `kerniq doctor`

Проверяет конфигурацию, установленные дополнения и отвечает ли LM Studio.
Код возврата `0` означает, что отчёт чистый. Код возврата `1` означает, что
в отчёте есть неудачи.

`kerniq models check` выполняет ту же проверку.

## `kerniq config validate`

Загружает `state/platform.toml` (файл создаётся при первом запуске, если его нет; каталога `config/` больше нет) и печатает провайдера по умолчанию, рабочее пространство и
`auto_install_deps`. Любое другое действие `config` печатает справку и
завершается с кодом `1`.

## `kerniq run`

Запускает одну задачу в сохранённом рабочем пространстве.

```bash
kerniq run --task "Say hello" --provider mock
kerniq run --task "Read the project" --workspace ./workspace --provider lm_studio
kerniq run --server http://HOST:8765 --api-key KEY --task "Read the project"
```

| Флаг | Значение |
|------|----------|
| `--task TEXT` | Обязательно. Цель пользователя. |
| `--workspace PATH` | Рабочее пространство для этой задачи. По умолчанию — `agent.workspace` в `state/settings.json`, затем `workspace_root` в `state/platform.toml`. |
| `--provider ID` | ID провайдера из `kerniq models list`. Не указывайте, чтобы использовать сохранённого провайдера. |
| `--server URL` | Обращение к уже запущенному Kerniq, например `http://10.0.0.8:8765`. Обязательно на другом компьютере. |
| `--api-key KEY` | API-ключ для `--server`. Ключ не заменяет адрес. |

Удалённый режим требует и адреса, и ключа. Отсутствующий адрес или ключ
завершает работу с кодом `2` и не запускает локального агента. `401` от
сервера означает, что ключ отклонён.

На локальном пути именованный `--provider`, к которому нельзя обратиться,
завершает работу с кодом `1`. См. примечание о провайдере в README про
единственный запасной вариант LM Studio.

## `kerniq models`

```bash
kerniq models list
kerniq models check
kerniq models loaded
kerniq models load --model MODEL [--alongside | --unload]
kerniq models unload-all
```

| Действие | Значение |
|----------|----------|
| `list` | Печатает все ID провайдеров. Затем перечисляет модели LM Studio, если сервер отвечает, или печатает `LM Studio: unreachable`. |
| `check` | То же, что `kerniq doctor`. |
| `loaded` | Модели, загрученные в LM Studio в данный момент. |
| `load` | Загружает `--model` или модель, сохранённую в настройках. Если уже загружена другая модель и вы не передали ни `--alongside`, ни `--unload`, интерактивный терминал спросит, что делать. Неинтерактивная оболочка завершается с кодом `2` и не угадывает. |
| `unload-all` | Выгружает все загруженные экземпляры LM Studio. |

`--alongside` загружает рядом с моделями, уже находящимися в памяти.
`--unload` выгружает неактивные модели, отличные от запрошенной, затем
загружает её.

## `kerniq tools`

```bash
kerniq tools list
kerniq tools settings
kerniq tools set web_search_enabled true
```

`list` печатает каждый обнаруженный инструмент и короткую фразу, которую
показывает интерфейс.

`settings` печатает сохранённый блок инструментов и путь к `state/tools.json`.

`set KEY VALUE` записывает одно поле. `true`/`false`/`yes`/`no` становятся
логическими значениями. Целое число становится int, дробное — float, всё
остальное остаётся строкой.

Переключатели, доступные сразу после установки:

| Ключ | По умолчанию |
|------|--------------|
| `fs_enabled` | true |
| `terminal_enabled` | true |
| `web_search_enabled` | true |
| `fetch_url_enabled` | true |
| `max_tool_output_chars` | 50000 |
| `fs_max_read_bytes` | 200000 |
| `fs_list_max_entries` | 500 |
| `fs_list_max_depth` | 5 |
| `terminal_default_timeout` | 30 |
| `terminal_max_output_chars` | 50000 |
| `web_search_max_results` | 5 |
| `web_search_timeout` | 20 |
| `fetch_url_timeout` | 20 |
| `fetch_url_max_bytes` | 100000 |

`fetch_url_max_bytes` — лимит символов уже очищенного текста, а не размер сырого HTML. Галочка Strip ads стоит у `web_search` и `fetch_url` и по умолчанию включена.

Среди встроенных имён инструментов — `read_file`, `write_file`, `create_file`,
`edit_file`, `delete_file`, `list_directory`, `create_directory`,
`file_exists`, `get_file_info`, `search_code`, `run_command`, `git_clone`, `web_search`
и `fetch_url`. Пакеты могут добавлять другие. `kerniq tools list` — живой
список. `create_file`, `write_file`, `edit_file` и `read_file` отклоняют
офисные расширения. Эти файлы не являются обычным текстом. Их может
обрабатывать отдельный плагин. Он не входит в это дерево.

## `kerniq plugins`

```bash
kerniq plugins list
kerniq plugins install owner/repo
kerniq plugins updates
kerniq plugins remove PLUGIN_ID --yes
kerniq plugins validate
kerniq plugins set plugin_web_ui -s port 9000
kerniq plugins set plugin_web_ui -s host 0.0.0.0 -s server_mode true
kerniq plugins ui
kerniq plugins ui --background
kerniq plugins ui --host 127.0.0.1 --port 8765
# Linux, из проекта: scripts/kerniq-ui.sh
```

| Действие | Значение |
|----------|----------|
| `list` | Плагины, обнаруженные в `plugins/`. Плагин с выключенным **Show in plugin list** пропускается. Печатает `on` или `off`, и ошибку, если загрузка не удалась. |
| `check PATH` | Сообщает, является ли этот каталог полноценным автономным плагином. |
| `install owner/repo` | Скачивает репозиторий GitHub, проверяет его и устанавливает в `plugins/<plugin_id>`. `--path FOLDER` устанавливает локальную папку. `--force` заменяет установленную копию. |
| `updates` | Сравнивает каждое установленное дополнение с GitHub-репозиторием или папкой, из которых оно было установлено. Плагины комплекта обновляются вместе с Kerniq. |
| `remove ID --yes` | Удаляет установленное дополнение. Web UI, Context Compact и Plugin Manager остаются. |
| `validate` | Записывает отсутствующие значения плагинов по умолчанию и заменяет значения, которые отклоняет схема. Затем загружает все плагины. Код `1`, если какой-то плагин не загрузился. |
| `set PLUGIN_ID -s NAME VALUE` | Сохраняет одну или несколько настроек этого плагина. Повторяйте `-s`. Недопустимое значение отклоняется, и ничего из этого вызова не применяется. |
| `ui` | Запускает Web UI и блокирует до Ctrl+C. `--background` возвращается сразу и пишет `logs/ui.log`. На Linux то же делает `scripts/kerniq-ui.sh`. |

Флаги `plugins ui`:

| Флаг | Значение |
|------|----------|
| `--host HOST` | Адрес привязки только для этого процесса. Не переписывает сохранённую настройку. |
| `--port PORT` | Порт только для этого процесса. |
| `-s NAME VALUE` | Сохранить настройку Web UI перед запуском сервера. Те же проверки, что и у `plugins set`. |

Настройки Web UI (`plugin_web_ui`):

| Ключ | По умолчанию | Значение |
|------|--------------|----------|
| `host` | `127.0.0.1` | `127.0.0.1` — только этот компьютер. `0.0.0.0` — все интерфейсы. Применяется при следующем запуске. |
| `port` | `8765` | TCP-порт, 1–65535. |
| `server_mode` | false | Один Kerniq для всех клиентов. После перезапуска принудительно `0.0.0.0`. |
| `lan_access` | false | Также привязывает `0.0.0.0`. Серверный режим уже делает это. |
| `show_footer` | true | Нижняя строка состояния. |
| `ui_locale` | `en` | Язык интерфейса. Английский встроен. Другие языки — импортируемые пакеты. |
| `log_level` | `warning` | `debug`, `info`, `warning`, `error` или `critical`. |

Если плагин Web UI не найден, команда печатает поисканные каталоги и
предлагает задать `KERNIQ_ROOT`.

## `kerniq autostart`

```bash
kerniq autostart on
kerniq autostart off
kerniq autostart status
```

`on` записывает запись входа в систему и не запускает второй UI, если один
уже открыт. Сервер запускается в фоне при следующем входе в систему. `off`
удаляет запись. Тот же переключатель есть в Web UI в разделе Interface, Startup.

| Система | Запись |
|---------|--------|
| Windows | Папка автозагрузки, `Kerniq UI.vbs` |
| Linux | Пользовательская служба systemd `kerniq-ui.service`, когда `systemctl --user` работает, иначе `~/.config/autostart/kerniq-ui.desktop` |
| macOS | `~/Library/LaunchAgents/com.kerniq.ui.plist` |

## `kerniq sessions`

```bash
kerniq sessions list
kerniq sessions show SESSION_ID
```

`list` печатает ID, цель и статус сессий из `sessions/`.
`show` печатает одну сессию. ID — это UUID, сохранённый вместе с этой
сессией. Отсутствующий ID завершает работу с кодом `1`.

## `kerniq server`

Адрес серверного режима, хранилище и API-ключ. Выполняйте это на машине,
которая размещает Kerniq, а не в браузере на другом ПК.

```bash
kerniq server show
kerniq server key
kerniq server key --rotate
kerniq server init
kerniq server debug on
kerniq server debug off
kerniq server debug status
kerniq server db --host 127.0.0.1 --port 3306 --user USER --password PASS --name kerniq
kerniq server set users-root /var/lib/kerniq/homes
kerniq server set quota-gb 8
kerniq server set model-url http://127.0.0.1:1234
```

| Действие | Значение |
|----------|----------|
| `show` | Адрес привязки, наличие API-ключа, корень папок пользователей, квота, URL модели и хранилище `mysql` или `json`. Ключ не печатается. |
| `key` | Печатает API-ключ, который должна отправлять удалённая консоль. Создаёт ключ, если его нет. |
| `key --rotate` | Заменяет ключ и печатает новый. Старые консоли перестают работать. |
| `init` | Спрашивает базу данных, порт UI, корень папок пользователей, дополнительные диски и нужно ли создать пользователя Linux с именем kerniq (да по умолчанию, без прав суперпользователя). |
| `debug on` | Печатает одноразовый URL. Этот браузер может видеть инструменты разработчика и реальную папку. Свобода хоста остаётся выключенной. Модель по-прежнему видит `./workspace`. |
| `debug off` | Забывает токен. Старая cookie разблокировки перестаёт работать. |
| `db` | Создаёт базу MySQL из флагов и сохраняет её URL. Пароль не печатается. Перезапустите Web UI, чтобы чаты использовали её. |
| `set users-root PATH` | Где создаются новые папки пользователей. Отклоняет корень диска и системные каталоги. Существующие папки остаются на месте. Перезапустите, чтобы применить. |
| `set quota-gb N` | Дисковый лимит на пользователя, от 1 до 10240. Перезапуск не требуется. |
| `set model-url URL` | LM Studio или Ollama на серверной машине. Должно начинаться с `http://` или `https://`. |

## `kerniq settings`

Общие настройки в `state/settings.json`, плюс обзор файлов инструментов и
плагинов.

```bash
kerniq settings show
kerniq settings set agent.max_iterations 20
kerniq settings set api.max_tokens null
kerniq settings reset
kerniq settings languages
kerniq settings language
kerniq settings language Russian
```

| Действие | Значение |
|----------|----------|
| `show` | Печатает все сохранённые секции. Сохранённый API-токен показывается как `***`. |
| `set SECTION.NAME VALUE` | Записывает одно поле. `true`/`false`, целые и дробные числа разбираются. `null` или `none` очищает необязательное число, например `api.max_tokens`. Неизвестная секция или значение, которое отклоняет схема, не сохраняется. |
| `reset` | Очищает блоки инструментов и плагинов. Основные настройки остаются. Значения по умолчанию записываются заново при следующей проверке этих компонентов. |
| `languages` | Перечисляет коды языков ответов и английские названия. |
| `language` | Печатает текущий язык ответов. |
| `language VALUE` | Устанавливает его. Принимает код (`ru`) или английское название (`Russian`). |

Секции в `settings.json`:

| Секция | Что управляет |
|--------|----------------|
| `agent` | `max_iterations`, `max_tokens`, `temperature`, `top_p`, `timeout_seconds`, `workspace`, `undo_history_size`, `loop_retries` |
| `api` | `provider`, `base_url`, `model`, `split_models`, `act_model`, `api_token`, `binary_path`, `temperature`, `max_tokens`, `auto_model_load`, `model_load_action` |
| `prompt` | `system_prompt`, `include_tool_catalog` |
| `chat` | Потоковая генерация, рассуждения, клавиша отправки, показ файловых операций, агрегация инструментов, `response_language`, `auto_approve_up_to`, Plan/Act (`agent_mode`, `auto_act_after_plan`, `mode_auto`, `compose_plan`), внешние вложения |
| `interface` | Макет, анимация, подсветка, мысли, уведомления |

`chat.auto_approve_up_to` — это `read_only`, `low`, `medium`, `high` или `all`.
`all` пропускает запрос человека. Критические действия по-прежнему требуют
реального канала подтверждения; в headless-режиме они отклоняются, когда
отвечать некому.

Ключи, влияющие только на оболочку: `chat.send_key` (`enter` или
`shift_enter`), `chat.file_ops_only`, `chat.aggregate_tools` и
`chat.show_reasoning_live`.

## `kerniq mcp`

```bash
kerniq mcp validate
kerniq mcp serve
kerniq mcp serve --workspace ./workspace
kerniq mcp install
```

| Действие | Значение |
|----------|----------|
| `validate` | Печатает, включён ли MCP, установлен ли SDK, настройку публикуемых инструментов и сколько клиентских серверов настроено. Код `1`, если SDK отсутствует. |
| `serve` | MCP-сервер на stdio. Блокирует. `--workspace` — корень, который могут трогать инструменты. По умолчанию — настроенное рабочее пространство. |
| `install` | Записывает переносимую конфигурацию MCP-клиента для этой машины и обновляет LM Studio, если он установлен. |

Публикуемые инструменты берутся из `[mcp] published_tools` в `state/platform.toml`.

- Пустой список публикует каждый обнаруженный инструмент, который политика
  безопасности запустила бы без участия человека. Инструменты плагинов и
  `update_plan` никогда не публикуются.
- `["*"]` публикует все некритичные инструменты, по-прежнему исключая
  инструменты плагинов.
- Явный список — это ручное разрешение (manual allow-list). Имена по-прежнему проверяются
  политикой, а инструменты плагинов по-прежнему отбрасываются.

Установите SDK через `python -m pip install -e ".[mcp]"` или `pip install mcp`.
INFO-логи из `mcp serve` идут в `state/mcp.log`, а не в stderr, поэтому
MCP-клиент не считает их ошибками.

## `kerniq update`

```bash
kerniq update
kerniq update -a
kerniq update -p web_ui
kerniq update --check
```

Сравнивает эту установку с последним релизом GitHub и ничего не ставит.
Без `-a` и `-p` проверяется только Kerniq. `-a` проверяет сначала Kerniq, потом установленные плагины.
`-p PLUGIN` проверяет один плагин. `-p` и `-a` вместе нельзя. `-y` принимается и ни на что не влияет.

`--repo owner/name` выбирает репозиторий Kerniq (по умолчанию `DimV3rs3/Kerniq`).

| Код возврата | Значение |
|--------------|----------|
| `0` | Проверка прошла. |
| `2` | Только с `--check`: есть что обновлять, установка не делалась. |
| `1` | Проверка не удалась, или такого плагина нет. |

Приватный репозиторий требует `GITHUB_TOKEN`.

## `kerniq upgrade`

```bash
kerniq upgrade
kerniq upgrade -y
kerniq upgrade -a -y
kerniq upgrade -p web_ui -y
```

Ставит то, о чём сообщил бы `kerniq update`. Сначала Kerniq, потом плагины.
`state/`, `sessions/`, `logs/`, `workspace/`, добавленные вами плагины
и языковые пакеты, которых нет в релизе, остаются. Если Web UI уже запущен, он перезапускается.
Если не запущен, запустите Kerniq сами.

Без `-y` команда спрашивает `Install these updates? [y/N]`. В терминале Enter означает нет.
Без терминала нужен `-y`. `-p` и `-a` вместе нельзя.

| Код возврата | Значение |
|--------------|----------|
| `0` | Уже актуально, установлено, или вы ответили нет. |
| `1` | Установка не удалась, плагина нет, или нужен `-y`, а его не передали. |

## `kerniq uninstall`

Также доступен как `kerniq remove`.

```bash
kerniq uninstall -y
kerniq uninstall -y --purge
kerniq uninstall -y --wipe-project
```

| Флаг | Значение |
|------|----------|
| `-y`, `--yes` | Не спрашивать подтверждение. |
| `--purge` | Также удалить `sessions/`, `logs/`, `state/` и `__pycache__` в корне проекта. |
| `--wipe-project` | Также удалить дерево исходников Kerniq с диска. Это необратимо. |

Удаление убирает консольный скрипт и только те пакеты, которые добавила эта
установка. Пакеты, которые уже были в системе, остаются. Без `-y` команда
спрашивает перед удалением чего-либо.