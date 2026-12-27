# CIE — Component Status

Легенда: **Реализовано** = код написан и проверен тестами. **Не начато** = нет кода.

## Этапы ТЗ

| Этап | Статус | Состав |
|---|---|---|
| 0. Исследование Kerniq | ✅ Реализовано | Plugin API, ToolRegistry, MCP-адаптер, settings; карта в DECISIONS.md |
| 1. Windows Runtime | ✅ Реализовано | Win32-слой (ctypes): окна, мышь, клавиатура, буфер, процессы, скриншоты |
| 1b. IPC Named Pipe | ✅ Реализовано | JSON-RPC 2.0 поверх byte-mode pipe + length-prefix framing; auth-хендшейк; тесты roundtrip/404/timeout |
| 2. Semantic Automation | ✅ Реализовано и проверено | UIA через `uiautomation` (опц. зависимость); ValuePattern/Invoke/Toggle/ExpandCollapse/SelectionItem/Scroll; computer.find / computer.inspect |
| 3. Orchestrator / Planner | ✅ Реализовано | Task FSM (валидируемые переходы), DAG-план с depends_on, VerificationEngine (9 критериев), RecoveryEngine (retry-policy, non-idempotent запрещён) |
| 4. MCP-инструменты | ✅ Реализовано | 18 инструментов computer.* (см. README); expose_to_agent=true; валидация аргументов до обращения к движку |
| 5. Agent | ✅ Реализовано | CIEAgent: системная инструкция, LLM-декомпозиция goals → actions (через Model Router), fallback на явные actions; computer.agent |
| 6. Model Router | ✅ Реализовано, проверено вживую | Provider-интерфейс, CapabilityRegistry (реальные probe вместо заявленных возможностей), ModelRouter (priority/fallback/timeout/concurrency); LM Studio на :1235 — живое тестирование (CIE_LLM_TESTS=1) |
| 7. OCR / Vision | ✅ Реализовано | Windows.Media.Ocr через winrt-пакеты (опц.); VisionService: VLM-description через router + локальное попиксельное сравнение (Pillow, без LLM); computer.ocr / computer.vision |
| 8. Video | ✅ Реализовано | Frame sampling через скриншоты (deadline-driven, emergency-aware), timestamps, delta-детект; ffmpeg-мультиплексирование опционально; computer.video |
| 9. Security / Stabilization | ✅ Реализовано | test_stability.py: конкурентные политики, contention-локи, emergency-отмена задачи, изоляция сессий, валидация входа |
| 10. Web UI панель | ✅ Реализовано | cie/webui/server.py: localhost-панель (stdlib HTTP), статус/задачи/сессии/аудит/approvals/модели + emergency-кнопки; test_webui_panel.py |
| 11. Application Adapters | ✅ Реализовано | cie/adapters/: фреймворк (base.py) + notepad/blender; action-типы adapter.<name>.<method> с risk-классификацией и блокировками; computer.adapter (list/invoke); 11 unit + 2 живых гейт-теста |
| 12. UI event monitoring + cloaked | ✅ Реализовано | cie/perception/ui_events.py (SetWinEventHook, ring buffer, drain-фильтры); DWMWA_CLOAKED-фильтрация окон; computer.ui_events; 8 unit + 3 живых гейт-теста |
| 14. Resource monitoring | ✅ Реализовано | cie/resources.py (GlobalMemoryStatusEx, GetProcessTimes/GetProcessMemoryInfo, LatencyTracker); замер латентности каждого действия в engine.execute + скриншотов; computer.get_resource_usage (21-й инструмент); 11 unit-тестов |

## Компоненты

| Компонент (ТЗ) | Статус | Примечание |
|---|---|---|
| Plugin manifest + entry point | ✅ Реализовано | загружается через PluginManager, статус AVAILABLE |
| MCP-инструменты (18 шт.) | ✅ Реализовано | регистрация через ToolRegistry, expose_to_agent=true |
| Risk classification | ✅ Реализовано | таблица + fail-closed, 5 уровней |
| Policy Engine (3 режима) | ✅ Реализовано | observer/assisted/autonomous, approval-флоу |
| Audit Log | ✅ Реализовано | JSONL в state_dir + память |
| Emergency Stop | ✅ Реализовано | освобождение клавиш/кнопок, приоритет над действиями |
| Session Manager | ✅ Реализовано | lifecycle, история действий |
| Resource Lock Manager | ✅ Реализовано | per-resource, deadlock-free порядок |
| Win32 слой (ctypes) | ✅ Реализовано | user32/gdi32/kernel32, DPI-aware |
| Mouse Executor | ✅ Реализовано | move/click/double/drag/scroll, hold-tracking |
| Keyboard Executor | ✅ Реализовано | tap/combo/type_text(unicode)/sequence, hold-tracking |
| Clipboard Executor | ✅ Реализовано | read/write/clear с ретраями |
| Window Manager | ✅ Реализовано | enumerate/activate/min/max/move/close + верификация |
| Process Executor | ✅ Реализовано | list/launch(hidden=)/run/terminate/wait |
| Screenshot (GDI) | ✅ Реализовано | виртуальный десктоп/монитор, BMP+PNG |
| Конфигурация + settings_schema | ✅ Реализовано | валидация, UI-совместимость |
| UIA / Semantic Executor | ✅ Реализовано и проверено | 11 semantic-действий; computer.find / computer.inspect |
| Тест 1 ТЗ (Блокнот) | ✅ Проверено | CIE_UIA_TESTS=1; ValuePattern SetValue без физического ввода |
| Orchestrator / Task FSM | ✅ Реализовано | валидируемые переходы, фоновые потоки, отмена |
| Planner (DAG) | ✅ Реализовано | depends_on, циклы/дубли reject, топология |
| Verification Engine | ✅ Реализовано | 9 критериев; unverifiable ≠ success |
| Recovery Engine | ✅ Реализовано | retry-budget, non-idempotent запрет, backoff |
| Model Router / Registry | ✅ Реализовано | probe-верификация, fallback, live-тест LM Studio |
| OCR (Windows.Media.Ocr) | ✅ Реализовано | winrt-пакеты, опциональная деградация |
| Vision (VLM + compare) | ✅ Реализовано | через router; локальное сравнение без LLM |
| Video (frame sampling) | ✅ Реализовано | timestamps, delta, опц. ffmpeg |
| Web UI панель | ✅ Реализовано | localhost stdlib HTTP, emergency-кнопки |
| C# native runtime | ✅ Реализовано (MVP) | native/windows/: .NET 8 console, JSON-RPC 2.0 поверх byte-mode pipe + length-prefix (побайтово совместим с cie/ipc), 25+ методов (окна/мышь/клавиатура/буфер/процессы); кросс-рантайм-тесты CIE_NATIVE_TESTS=1 (6/6). Вынос execution Python→C# — следующий шаг |
| Application Adapters (notepad, blender) | ✅ Реализовано | этап 11; blender деградирует gracefully (не установлен) |
| UI event monitoring / cloaked-фильтрация | ✅ Реализовано | этап 12; WinEventMonitor + DWMWA_CLOAKED |
| Resource monitoring / computer.get_resource_usage | ✅ Реализовано | этап 14; system memory, per-process CPU%/RAM, top-N, latency stats |
| Нативный видеоввод модели | ❌ Не начато | зависит от backend; registry фиксирует fact |

## Тесты

- По умолчанию: `python -m pytest plugins/computer_interaction/tests -q` — 164 passed, 11 skipped
  (живые гейты выключены; 6 из них — CIE_NATIVE_TESTS).
- С UIA-гейтом: `CIE_UIA_TESTS=1 python -m pytest ...` — 171 passed, 1 skipped
  (Блокнот + адаптеры + события).
- С UIA + native гейтами: `CIE_UIA_TESTS=1 CIE_NATIVE_TESTS=1 python -m pytest ...`
  — 177 passed, 1 skipped (прогнано дважды подряд, стабильно).
- С обоими + LLM: `CIE_UIA_TESTS=1 CIE_LLM_TESTS=1 python -m pytest ...` — требует LM_API_TOKEN.
- End-to-end: `python plugins/computer_interaction/tests/smoke_e2e.py` — SMOKE OK
  (PluginManager загрузил плагин, 21 инструментов computer.*, HIGH_RISK отклонён политикой).

## Найденные особенности среды (зафиксировать)

1. На этой сборке Windows (10.0.26300) `GetDC`/`ReleaseDC` экспортируются из
   `user32`, а не из `gdi32` — решено резолвингом по доступности (`win32._first`).
2. Python 3.14: `ctypes.wintypes` не имеет `WNDENUMPROC` — определён свой
   `BOOL_ENUM_PROC`.
3. Ловушка contextlib: временный context manager освобождает блокировку при GC
   (GeneratorExit → finally) — учитено в тестах и документации.
4. Новый Блокнот (Win11): редактор — DocumentControl (не EditControl); ValuePattern
   у библиотеки `uiautomation` называется `Value` (не `CurrentValue`); заголовок
   лок locale-зависим («Блокнот»); Popen.pid ≠ pid окна-владельца (handoff).
   Блокнот показывает диалог «файл не найден» для несуществующего файла — тест
   создаёт файл заранее.
5. COM-инициализация на worker-потоках asyncio обязательна (UIAutomationInitializerInThread).
6. **`CreateWindowExW` через ctypes вызывает access violation** на этой сборке
   Python 3.14 (проверены все варианты marshal-а; RegisterClassW работает).
   Тестовые окна создаются отдельным процессом; out-of-context WinEvent-хук
   с process_id=0 видит систему целиком.
7. **`UninstallWinEventHook` экспортируется как `UnhookWinEvent`** — резолвинг
   по обоим именам.
8. **OBJECT_DESTROY события могут нести pid=0** — окно уже уничтожено на момент
   запроса pid; destroy-события матчатся по hwnd.
9. **Ядро Kerniq патчит `subprocess.Popen` process-wide** (`Kerniq/__init__` →
   `_quiet_windows()` → `install_hidden_subprocess()`): все дочерние процессы
   получают STARTF_USESHOWWINDOW/SW_HIDE. Для GUI-приложений desktop-автоматации
   `ProcessExecutor.launch(..., hidden=False)` передаёт явный visible startupinfo
   (патч не затирает переданный startupinfo). Без этого Блокнот/Blender
   запускаются со скрытым окном и физический ввод (foreground) не работает.
10. Raw `CreateNamedPipeW` на этой сборке отклоняет message-mode flags и
   `PIPE_REJECT_REMOTE_CLIENTS` (error 87), хотя .NET их принимает. IPC-слой
   использует byte-mode + собственный length-prefix framing (границы сообщений
   обеспечивает protocol.py, а не флаг pipe).
11. 64-bit handles: без явного `restype = c_void_p` ctypes обрезает дескриптор
   до c_int (INVALID_HANDLE_VALUE → error 6) — прототипы CreateFileW/CreateNamedPipeW
   объявлены явно.
12. .NET P/Invoke: сигнатура Win32-функции должна быть полной (ReadFile — 5
   параметров, включая `lpOverlapped`). Неполная сигнатура → вызывающая сторона
   не передаёт хвостовые аргументы → callee читает мусор из регистров →
   AccessViolationException (проверено empirically при отладке C# runtime).
13. Git Bash/MSYS искажает аргументы вида `\\.\pipe\...` (схлопывает двойные
   бэкшлиши → CreateNamedPipe error 123). Имя pipe передавать через переменную
   окружения или из Python subprocess (без MSYS-конвертации) — так делают
   тесты и production-клиент.
14. **Флак сценария 7 ТЗ (1 из 6–8) устранён корневой причиной**: planner
   сортировал независимые шаги по случайным hex step_id → недетерминированный
   порядок исполнения → timing-сценарии падали. Исправлено стабильной
   топологией (declaration order) + регрессионный тест. Прогон: 6/6.