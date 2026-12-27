# Написание плагина

Язык: [English](../../plugins/development.md) | **Русский**

Плагин — это один каталог внутри `plugins/`. Другой человек может просто скопировать эту папку, и Kerniq обнаружит её. Ничего в ядре не импортируется по имени плагина.

```
plugins/my_plugin/
  manifest.toml
  main.py
  tools/__init__.py
  README.md
```

`tools/` необязателен. Пакет инструментов в `src/Kerniq/tools/packs/<name>/` — та же идея для инструментов, поставляемых вместе с Kerniq: одна папка, манифест, инструменты и README. Пакеты обнаруживаются автоматически. Не добавляйте захардкоженный импорт при создании пакета.

## Манифест

```toml
[plugin]
plugin_id = "my_plugin"
name = "My plugin"
version = "1.0.0"
api_version = "1.0"
entry_point = "main.PluginImpl"
description = "What this plugin does."

[capabilities]
tools = true

[tools]
expose_to_agent = false
```

`expose_to_agent` применяется к каждому инструменту, загруженному из `tools/`. По умолчанию — `false`, если блок отсутствует. Устанавливайте `true`, только если модель должна иметь возможность вызывать эти команды. Скрытый инструмент всё равно регистрируется, поэтому плагин может его вызывать. Он не попадает в промпт модели, список CLI и MCP. Открытый инструмент плагина сразу в основном списке. Инструменты MCP — нет: модель вызывает `view_mcps`, затем `import_mcp_tools` для одного сервера, и только этот чат видит `mcp.<сервер>.<инструмент>`.

## Класс плагина

Унаследуйтесь от `Plugin` из `Kerniq.plugins.base`. `initialize` запускает плагин. Регистрировать инструменты там не обязательно. Инструменты из папки загружаются после того, как `initialize` вернёт true.

```python
from Kerniq.plugins.base import Plugin

class PluginImpl(Plugin):
    async def initialize(self, context):
        self._context = context
        return True

    async def shutdown(self):
        return None
```

## Инструменты, живущие в папке

`plugins/my_plugin/tools/__init__.py` экспортирует `create_tools(plugin)`.

```python
from Kerniq.interfaces.tools import Tool, ToolResult

class MyTool(Tool):
    def __init__(self, plugin):
        self._plugin = plugin

    @property
    def tool_id(self):
        return "my_tool"

    @property
    def name(self):
        return "my_tool"

    @property
    def description(self):
        return "Used by this plugin. Not an agent command unless the manifest exposes it."

    @property
    def input_schema(self):
        return {"type": "object", "properties": {}}

    async def execute(self, arguments, context):
        return ToolResult(success=True, output="ok")

def create_tools(plugin):
    return [MyTool(plugin)]
```

Не вызывайте `context.register_tool` из `initialize` для этих инструментов. Это делает загрузчик, применяя `expose_to_agent`. `register_tool` по-прежнему существует для инструментов, создаваемых в момент выполнения. Этот путь тоже является приватным, если вы не передали `expose_to_agent=True` или не установили `_agent_visible = True` на инструменте перед регистрацией.

## Расширение другого плагина

Хост перечисляет слоты. Гость предлагает вклад (contributions). Вклад подключается только тогда, когда id хоста совпадает, а слот указан хостом в его списке. При сканировании `initialize` не вызывается.

```python
class PluginImpl(Plugin):
    def extension_slots(self):
        return ["settings", "panel"]

    def contributions(self):
        return [{
            "host": "plugin_web_ui",
            "slot": "settings",
            "id": "my_plugin",
            "label": "My plugin",
            "icon": "puzzle",
        }]
```

Web UI предоставляет слоты `settings` и `panel`. Отдельный плагин может заполнить любой из них после установки. Он не входит в комплект по умолчанию. Хост, который не возвращает слотов, расширить нельзя, даже если гость его назовёт.

## Установка

Стандартный комплект уже включает Web UI, Context Compact, Plugin Manager и Skill Manager. Остальные плагины устанавливаются отдельно.

`kerniq plugins check FOLDER` сообщает, является ли каталог полноценным автономным плагином. `kerniq plugins install owner/repo` скачивает плагин. `kerniq plugins install --path FOLDER` устанавливает локальную папку. `kerniq plugins updates` сравнивает установленные дополнения с источником, из которого они были установлены. `kerniq plugins remove ID --yes` удаляет дополнение. Web UI, Context Compact, Plugin Manager и Skill Manager удалить нельзя.

Перезапустите Kerniq после установки. `kerniq plugins list` показывает, что загружено. `kerniq plugins validate` записывает отсутствующие настройки и отклоняет значения, которые схема не разрешает. Поля настроек берутся из `settings_schema()` на классе плагина. См. [settings.md](settings.md).