# CIE Architecture

## Position in Kerniq

CIE — отдельный плагин (`plugins/computer_interaction`), загружаемый штатным
`PluginManager` Kerniq. Ядро Kerniq не изменено. Плагин регистрирует инструменты
в `ToolRegistry`; MCP-адаптер ядра публикует их по allow-list без изменений ядра.

## Слои и границы

```
MCP / Agent / CLI
        │  ToolResult (ядро Kerniq)
tools/  ──────────────────────────────────────────────  публичный API
        │  ActionSpec / запросы состояния
engine.py  ← единственная точка входа в исполнение
        │
security/  policy → risk → audit → emergency          граница безопасности
        │
session/   locks → manager                            конкурентность
        │
execution/ win32 (ctypes) → user32/gdi32/kernel32     физический доступ
perception/ screenshot (GDI BitBlt)                   наблюдение
```

Правило: **ни один экзекьютор не принимает решений о политике, ни один тул не
обращается к Win32 напрямую.** Всё, что меняет состояние машины, проходит через
`CIEEngine.execute()`: проверка emergency → `PolicyEngine.evaluate` → аудит →
блокировки ресурсов → обработчик → `ActionResult`.

## Ключевые решения

1. **Win32 через ctypes, ноль новых зависимостей.** Ядро Kerniq имеет только
   `httpx`+`pydantic`; добавление pywin32/comtypes в базовый образ — риск для
   всех плагинов. ctypes покрывает весь необходимый слой этапа 1–2. UIA (этап 2)
   будет подключаться через comtypes как *опциональную* зависимость с деградацией.
2. **Координаты — физические пиксели.** `SetProcessDPIAware` при загрузке;
   нормализация в пространство SendInput 0..65535 живёт только в `mouse.py`.
3. **Классификация риска — таблица, fail-closed.** Неизвестный тип действия =
   HIGH_RISK. Модель не может понизить риск на вызове.
4. **Эммерджи-стоп не зависит от LLM.** `EmergencyController` — threading.Event +
   колбэки освобождения удерживаемых клавиш/кнопок; проверяется перед каждым
   input-primиситивом.
5. **Блокировки ресурсные, не глобальные.** `ResourceLockManager` keyed по
   `kind:ident` (окно, дисплей, буфер, ввод). Порядок захвата — сортировка ключей
   (дедлок-фри).
6. **BMP как базовый формат скриншота.** Пиется чистым stdlib (struct); PNG —
   опционально через Pillow, если установлен.

## Известные ограничения (зафиксированы честно)

- Cloaked DWM-окна (свёрнутые UWP) видны в EnumWindows как visible; фильтрация
  через DwmGetWindowAttribute(DWMWA_CLOAKED) — задача этапа 2.
- `SetForegroundWindow` может отклоняться политикой фокуса Windows; реализован
  fallback через AttachThreadInput, но не всегда достаточен для чужих процессов.
- Approval-флоу MVP: действие отклоняется с `approval_request_id`; после
  `computer.approve` вызывающий повторждает действие (автоматического
  продолжения ожидания пока нет).
- IPC Named Pipe (Python↔C# Runtime) — этап 1b/3 по ТЗ; сейчас всё в одном
  процессе, но слой execution/ готов к выносу за границу процесса.