# Пакеты инструментов (tool packs)

Язык: [English](../../plugins/tool_packs.md) | **Русский**

Инструменты сгруппированы в **папочные пакеты** в `src/Kerniq/tools/packs/<pack_id>/`.

## Структура

```
packs/filesystem/
  manifest.toml
  __init__.py      # класс Pack(ToolPack)
  tools.py
  resources/       # необязательные ресурсы
```

## Контракт

- `ToolPack.pack_id`, `name`, `include_in_plan`, `create_tools(workspace, **kwargs)`
- Каждый `Tool` реализует `settings_schema`, `apply_settings`, `display_phrase` и `include_in_plan`
- `include_in_plan` — переключатель режима Plan. Значение пакета служит умолчанию для инструментов, которые не выбрали своё. Сохранённая настройка конкретного инструмента имеет приоритет. `update_plan` всегда доступен в режиме Plan. Новые инструменты остаются в стороне, пока флаг не включён.
- `display_phrase` — английский текст после счётчика вызовов (`files read`, `commands`). Kerniq передаёт этот текст как есть. Пакеты и инструменты не содержат других языков и не знают, какая оболочка их показывает.
- Загрузчик: `Kerniq.tools.loader.load_all_tools` / `register_builtin_tools`

## Встроенные пакеты

| pack_id | include_in_plan | инструменты |
|---------|-----------------|-------------|
| filesystem | нет (читатели включают сами) | file_exists, read/write/create/edit/delete_file, list_directory, search_code, … |
| terminal | нет | run_command |
| web | да | web_search, fetch_url |
| plan | да | update_plan |

## Совместимость

`from Kerniq.tools.filesystem import FileSystemTools` по-прежнему работает (shim-слой).