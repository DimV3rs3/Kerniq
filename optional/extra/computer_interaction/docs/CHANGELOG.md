# CIE — CHANGELOG

## 0.7.2 — 2026-12-27

### Исправлено
- `kerniq_version` был `0.1.x`, поэтому Kerniq 0.2.1 отказывался загружать плагин. Теперь диапазон `>=0.1.0`.

## 0.7.1 — 2026-12-10 (Исправление: детерминированный порядок шагов плана)

### Исправлено
- `cie/planner.py::topological_order`: независимые шаги выполнялись в случайном
  порядке (очередь сортировалась по случайным hex step_id). Это делало
  timing-зависимые live-сценарии флаки-зависимыми: сценарий 7 ТЗ (закрытие окна
  во время задачи) падал примерно в 1 случаях из 6–8, когда все три
  semantic-шага успевали выполниться до kill. Теперь порядок среди независимых
  шагов детерминирован (declaration order); регрессионный тест в
  test_planner.py. Прогон сценария 7: 6/6 стабильно (до фикса 1/6 флак).

## 0.7.0 — 2026-12-10 (C# Windows native runtime: Этап 1 ТЗ, native-слой)

### Добавлено
- `native/windows/`: первое полноценное C#-приложение CIE (.NET 8, console):
  - `Native.cs` — P/Invoke user32/kernel32/psapi (окна, ввод, буфер, DPI);
  - `PipeNative.cs` — именованный канал (byte-mode) + length-prefix framing,
    побайтово совместим с `cie/ipc/protocol.py` (4-byte LE + UTF-8 JSON,
    лимит 16 MiB, auth-хендшейк);
  - `RpcServer.cs` — JSON-RPC 2.0 сервер (System.Text.Json), auth-гейт,
    маппинг ошибок в стандартные коды (-32700/-32600/-32601/-32602/-32603,
    CIE: -32000/-32001/-32002);
  - `Methods.cs` — 25+ методов: ping, server_info, list_windows, window_state,
    activate/minimize/maximize/restore/move/resize/close_window, mouse_move/
    click/down/up/scroll, key_tap/key_combo/type_text, clipboard_read/write/
    clear, launch_process, terminate_process, shutdown;
  - `Executors.cs` — оконные/вводные/буферные/процессные операции (те же
    контракты координат, что и в Python: физические пиксели, DPI-aware);
  - `Program.cs` — CLI (--pipe/--token, env CIE_IPC_PIPE/CIE_IPC_AUTH_TOKEN,
    CIE_NATIVE_LOG — файловая диагностика).
- Кросс-рантайм-тесты `tests/test_native_runtime.py` (гейт CIE_NATIVE_TESTS=1):
  auth+ping, отказ неверного токена, method_not_found, clipboard roundtrip,
  list_windows, mouse_move через Python PipeClient → C# сервер. 6/6 passed.
- Сборка: `dotnet build native/windows/CIE.Windows/CIE.Windows.csproj -c Release`
  (SDK 9/10 собирают net8.0-windows; предупреждений 0, ошибок 0).

### Исправлено (по ходу — зафиксировано в DECISIONS #21 и COMPONENT_STATUS)
- Точные P/Invoke-сигнатуры ReadFile/WriteFile (5 параметров): неполная
  сигнатура давала AccessViolation (callee читал мусор из регистров).
- Двойное фреймирование ответов C# (Envelope + Frame) — дублирование length-prefix удалено.
- Busy-spin сервера после отключения клиента: ReadFrame теперь отличает
  «клиент ушёл» (empty frame → переустановка ConnectNamedPipe).
- Утечка дескриптора клиента в тесте неверного токена (одиночная инстанция
  pipe оставалась занятой).

## 0.6.0 — 2026-12-10 (Этап 14: Resource monitoring)

### Добавлено
- `cie/resources.py`: ResourceMonitor (GlobalMemoryStatusEx; per-process
  CPU%/RAM через GetProcessTimes + GetProcessMemoryInfo/psapi; top-N по
  working set; protected-процессы деградируют в None, не роняют запрос)
  и LatencyTracker (потокобезопасный rolling avg/p50/p95/max по метке).
- win32.py: прототипы GlobalMemoryStatusEx/OpenProcess/GetProcessTimes/
  GetProcessMemoryInfo, структуры MEMORYSTATUSEX/PROCESS_MEMORY_COUNTERS/
  FILETIME, PROCESS_QUERY_LIMITED_INFORMATION.
- Замер латентности: engine.execute записывает duration каждого действия
  (включая denied-ветку), ScreenshotService.capture_display — латентность
  захвата (engine прокидывает трекер).
- MCP-инструмент `computer.get_resource_usage` (READ_ONLY): pid/top/cpu_sample
  — итого 21 инструмент computer.*.
- Тесты: tests/test_resources.py — 11 unit; smoke_e2e обновлён (21 инструмент,
  проверка get_resource_usage). Прогон: 163 passed по умолчанию,
  170 passed с CIE_UIA_TESTS=1; SMOKE OK.

## 0.5.0 — 2026-12-08 (Этап 12: UI event monitoring + cloaked-фильтрация)

### Добавлено
- `cie/perception/ui_events.py`: WinEventMonitor на SetWinEventHook
  (WINEVENT_OUTOFCONTEXT, отдельный поток с message pump, ring buffer,
  drain-фильтры по pid/event-name/event-id/hwnd/limit, счётчик dropped).
  17 именованных object-событий; резолвинг UninstallWinEventHook/UnhookWinEvent
  (на сборке 26300 экспорт именуется UnhookWinEvent).
- DWMWA_CLOAKED-фильтрация окон: `WindowInfo.is_cloaked`, параметр
  `include_cloaked` у list_windows/find_window; _is_cloaked никогда не бросает.
- Action-типы ui_events_start/stop/drain/status (risk: LOW/READ_ONLY) +
  MCP-инструмент `computer.ui_events` (start/stop/status/drain/clear) —
  итого 20 инструментов.
- Тесты: 8 unit (plumbing drain/фильтры/ring buffer/cloaked/действия движка)
  + 3 живых гейт-теста (реальный поток событий Блокнота: create/destroy).

### Зафиксированные особенности среды (этап 12)
- `CreateWindowExW` через ctypes на этой сборке Python 3.14 вызывает access
  violation во всех вариантах marshal-а — тестовые окна создаются отдельным
  процессом (notepad); out-of-context хук с process_id=0 видит систему целиком.
- OBJECT_DESTROY события могут нести pid=0 (окно уже уничтожено на момент
  запроса pid) — destroy-события матчатся по hwnd.
- `UninstallWinEventHook` экспортируется как `UnhookWinEvent`.

## 0.4.0 — 2026-12-08 (Этап 11: Application Adapters)

### Добавлено
- Фреймворк адаптеров (`cie/adapters/base.py`): ApplicationAdapter ABC,
  AdapterRegistry, AdapterMethod (risk + resource locks); detect() никогда не
  бросает; graceful-деградация при отсутствии приложения.
- Notepad-адаптер: open_file / launch / set_text / get_text / save / close;
  текстовый ввод через UIA ValuePattern (без физического ввода), сохранение
  Ctrl+S с блокировкой keyboard; поиск окна по имени файла/локали.
- Blender-адаптер: version / run_script / run_expr через background CLI
  (`--python` / `--python-expr`); CIE_BLENDER_EXECUTABLE override; при отсутствии
  Blender — AdapterUnavailable (проверено stub-исполняемым файлом в тестах).
- Движок: action-типы `adapter.<name>.<method>` регистрируются в risk-таблице
  с заявленным адаптером риском и в _ACTION_LOCKS с заявленными блокировками —
  адаптеры проходят тот же конвейер политика/аудит/блокировок.
- MCP-инструмент `computer.adapter` (list/invoke) — итого 19 инструментов.
- Тесты: 11 unit (реестр, fail-closed неизвестных типов, stub-адаптер через
  движок, blender stub) + 2 живых гейт-теста (CIE_UIA_TESTS=1: полный цикл
  Блокнота через адаптер и через computer.act action-типы).

### Исправлено
- Порядок инициализации движка: _register_adapter_actions() после создания
  _handlers.
- Notepad-адаптер: перехват CIEError (semantic-операции бросают его, а не
  AdapterError) при переборе control_type.

## 0.3.0 — 2026-12-07 (Этапы 3–10 + IPC)

### Добавлено
- **Этап 3 — Orchestrator/Planner/Verification/Recovery:**
  - `cie/orchestrator.py`: Task FSM с валидируемой таблицей переходов
    (CREATED→VALIDATING→PLANNING→EXECUTING→VERIFYING→COMPLETED + WAITING_FOR_APPROVAL/
    PAUSED/RECOVERING/FAILED/CANCELLED/TIMED_OUT), фоновые потоки, отмена, дедлайны.
  - `cie/planner.py`: DAG-план (depends_on, детект циклов/дублей, топология),
    DeterministicPlanner; LLM-планирование — через Agent (этап 5).
  - `cie/verification/engine.py`: 9 критериев (window/process/file/clipboard/element);
    unverifiable ≠ success.
  - `cie/recovery/engine.py`: retry-budget, запрет авто-повтора non-idempotent,
    экспоненциальный backoff, неотключаемые коды ошибок (EMERGENCY_STOP, RISK_BLOCKED…).
- **Этап 4 — MCP:** `computer.task` (submit/status/list/cancel), `computer.get_capabilities`
  (contract_version, executors, модели, OCR/UIA); валидация аргументов до обращения
  к движку. Всего 18 инструментов computer.*.
- **Этап 5 — Agent:** `cie/agent.py` (системная инструкция, LLM-декомпозиция goals →
  actions через Model Router, fallback на явные actions, MissingInformationError вместо
  выдумывания), `computer.agent`.
- **Этап 6 — Model Router:** `cie/models/` (base/registry/router/providers/openai_compat);
  CapabilityRegistry с реальными probe-тестами (text/image/tools/structured) вместо
  заявленных возможностей; приоритеты, fallback, таймауты, ограничение параллельности;
  токен только из окружения (никогда не персистится). Живая проверка LM Studio (:1235,
  CIE_LLM_TESTS=1, малая модель).
- **Этап 7 — OCR/Vision:** `cie/perception/ocr.py` (Windows.Media.Ocr через winrt,
  опциональная деградация, bounding boxes; честный confidence=None — Windows OCR не
  даёт per-word confidence), `cie/perception/vision.py` (VLM-description через router
  + локальное попиксельное сравнение без LLM), `computer.ocr`, `computer.vision`.
- **Этап 8 — Video:** `cie/perception/video.py` (frame sampling через скриншоты,
  deadline-driven темп, timestamps, delta-детект, emergency-aware; опциональный
  ffmpeg-мультиплекс), `computer.video`.
- **Этап 9 — Stability:** `tests/test_stability.py` (конкурентные политики ×16 потоков,
  contention-локи, emergency-отмена задачи, изоляция сессий, валидация входа).
- **Этап 10 — Web UI панель:** `cie/webui/server.py` (localhost stdlib HTTP:
  статус/задачи/сессии/аудит/approvals/модели + emergency-кнопки, авто-refresh),
  `actions()`/`run_action()` в main.py для shell, настройки webui_*.
- **IPC Named Pipe:** `cie/ipc/` (protocol.py: JSON-RPC 2.0 + length-prefix framing,
  лимит 16 MiB; server.py: byte-mode pipe, auth-хендшейк токеном, PIPE_REJECT_REMOTE
  не используется из-за особенности сборки; client.py: exact-read, RLock,
  64-bit handles). Тесты: roundtrip, method_not_found, auth, stop, oversize.
- `ProcessExecutor.launch(..., hidden=)`: явный startupinfo для GUI-приложений
  (обход process-wide патча subprocess.Popen в ядре Kerniq — см. COMPONENT_STATUS п.6).

### Исправлено
- Имя файла контрактов `cie/models.py` → `cie/contracts.py` (пакет `cie/models/`
  затенял модуль); импорты обновлены во всех модулях и тестах.
- IPC: byte-mode + собственный framing (message-mode flags отклоняются raw
  CreateNamedPipeW на этой сборке, error 87); 64-bit handle restype; сервер
  переживает отключение клиента и корректно останавливается.
- Orchestrator: финальный переход через VERIFYING (таблица переходов — единственный
  источник истины); явные id шагов дляdepends_on; тест Блокнота создаёт файл заранее
  (иначе «файл не найден» вместо редактора) и ищет окно по pid/заголовку с fallback.

### Тесты
- 118 passed по умолчанию; 120 passed с гейтами (CIE_UIA_TESTS=1, CIE_LLM_TESTS=1);
  smoke_e2e: 18 инструментов, HIGH_RISK отклонён, SMOKE OK.

## 0.2.0 — 2026-12-07 (Этап 2: Semantic Automation)

### Добавлено
- UIA-слой перцепции (`cie/perception/uia.py`): BFS-поиск с бюджетом узлов,
  лимиты глубины/размера дерева, сериализация элементов, опциональная зависимость
  `uiautomation` с корректной деградацией.
- SemanticExecutor (`cie/execution/semantic.py`): find / get_text / set_value /
  invoke / toggle / expand / collapse / select / focus / scroll через Control
  Patterns; scope по hwnd/title/pid; COM-инициализация на worker-потоках.
- 11 semantic-действий в движке с risk-классификацией (find/get_text/tree —
  READ_ONLY, set_value/toggle/expand/collapse/select/focus/scroll — LOW,
  invoke — MEDIUM).
- MCP-инструменты `computer.find`, `computer.inspect` (итого 12).
- Тесты: 7 unit (логика критериев/резолвера на заглушках) + живой сценарий ТЗ №1
  (Блокнот: ValuePattern SetValue → чтение → Ctrl+S → проверка файла), гейт
  CIE_UIA_TESTS=1.

### Исправлено
- `GetDC/ReleaseDC` резолвятся из user32 или gdi32 (зависит от сборки Windows).
- `_matches`: корректная обработка exact_name и control_type.
- ValuePattern: свойство `Value` (uiautomation) / `CurrentValue` (raw UIA).

## 0.1.0 — 2026-12-07

### Добавлено
- Плагин `computer_interaction`: manifest.toml + main.py (PluginImpl),
  загружается штатным PluginManager Kerniq, статус AVAILABLE.
- 10 MCP-инструментов: `computer.get_state`, `computer.get_apps`,
  `computer.get_displays`, `computer.capture`, `computer.act`,
  `computer.wait`, `computer.session`, `computer.stop`, `computer.approve`,
  `computer.get_audit_log`.
- Win32-слой на ctypes (user32/gdi32/kernel32), DPI-aware, координаты —
  физические пиксели.
- Экзекьюторы: мышь (move/click/double/drag/scroll), клавиатура
  (tap/combo/type_text/sequence, unicode-ввод), буфер обмена (read/write/clear
  с ретраями), окна (enumerate/activate/min/max/move/close + верификация),
  процессы (list/launch/run/terminate/wait).
- Скриншоты через GDI BitBlt: виртуальный десктоп и отдельные мониторы,
  BMP (stdlib) / PNG (опционально Pillow), метаданные с revision.
- Безопасность: risk-таблица fail-closed, PolicyEngine (observer/assisted/
  autonomous), approval-флоу, аудит JSONL, EmergencyController с освобождением
  удерживаемого ввода.
- Сессии (SessionManager) и блокировки ресурсов (ResourceLockManager,
  deadlock-free порядок захвата).
- Конфигурация с валидацией + settings_schema для UI/CLI.
- Тесты: 34 (unit + интеграционные на живом Windows) + smoke_e2e.py
  ( end-to-end через PluginManager: SMOKE OK).

### Изменено в ядре Kerniq
- Ничего. Плагин не требует изменений ядра.