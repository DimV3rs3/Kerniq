# Настройки компонентов (инструменты и плагины)

Язык: [English](../../plugins/settings.md) | **Русский**

## Модель

Каждый инструмент/плагин может реализовать:

```python
def settings_schema(self) -> SettingsSchema | None: ...
def apply_settings(self, values: dict) -> None: ...
@property
def category(self) -> str:  # только для инструментов
```

`SettingsSchema` / `SettingField` находятся в `Kerniq.interfaces.settings_schema`.

## Хранилище

Три файла, общие для консоли и оболочки:

- `state/settings.json` — агент, API, промпт, чаты
- `state/tools.json` — переключатели инструментов и значения инструментов
- `state/plugins.json` — значения плагинов

При первом запуске записываются значения по умолчанию. Изменение с любой из сторон заменяет эти значения в том же файле. Проверка (validation) добавляет отсутствующий компонент со значениями схемы по умолчанию. Компонент, который больше не установлен, удаляется из своего файла.

`kerniq plugins validate` и загрузка инструментов выполняют эту сверку. Удаление плагина также сразу убирает его блок.

## Интерфейс

Настройки → Инструменты / Плагины:

- Слева: сгруппированный список (чекбокс = включение; клик по **имени** = панель подробностей)
- Справа: поля из `settings_schema()`
- Кнопка «Сохранить» неактивна, пока нет изменений; при уходе с Workspace появляется предупреждение о несохранённом
- Сброс выбранного / сброс всех

## CLI

Полный список команд, включая `settings set`, `tools set` и `plugins set`, —
в [cli.md](../cli.md).

```bash
python -m Kerniq settings show
python -m Kerniq settings reset
```

## Каркас (scaffold)

```python
from pathlib import Path
from Kerniq.devtools.plugin_scaffold import PluginScaffoldGenerator, ToolScaffoldGenerator
PluginScaffoldGenerator(Path("examples/plugins")).generate("my_plugin", "My Plugin", "desc")
ToolScaffoldGenerator(Path("src/Kerniq/tools")).generate("my_tool_id", "my_tool", "other")
```