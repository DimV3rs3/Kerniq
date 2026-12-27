# Computer Interaction Engine (CIE)

Второе исполнительное ядро Kerniq: взаимодействие с компьютером на уровне
пользователя (окна, мышь, клавиатура, буфер обмена, скриншоты) и программном
уровне (процессы, команды), за единой границей безопасности.

## Статус

Этапы 0–14 ТЗ + C# native runtime (MVP) — **реализованы и проверены**
(164 теста по умолчанию; 177 с UIA+native гейтами; e2e smoke через PluginManager).
Подробности: [docs/COMPONENT_STATUS.md](docs/COMPONENT_STATUS.md).

## MCP-инструменты (21)

| Инструмент | Назначение | Риск |
|---|---|---|
| `computer.get_state` | состояние десктопа: окна, дисплеи, курсор, режим, удержанные клавиши | READ_ONLY |
| `computer.get_apps` | список процессов | READ_ONLY |
| `computer.get_displays` | геометрия дисплеев | READ_ONLY |
| `computer.capture` | скриншот виртуального десктопа/монитора (BMP/PNG) | READ_ONLY |
| `computer.find` | поиск UI-элементов через UIA (name/automation_id/class/control_type) | READ_ONLY |
| `computer.inspect` | сериализованное дерево UI с лимитами глубины/размера | READ_ONLY |
| `computer.wait` | ожидание условия (окно/процесс/файл/буфер) с дедлайном | READ_ONLY |
| `computer.ocr` | распознавание текста (Windows.Media.Ocr) | READ_ONLY |
| `computer.get_audit_log` | хвост аудит-журнала | LOW |
| `computer.act` | выполнение действий (мышь, клавиатура, буфер, окна, процессы, semantic) — каждое действие проверяется политикой индивидуально | по действию |
| `computer.session` | жизненный цикл сессий | LOW |
| `computer.stop` | emergency stop / reset / status | LOW |
| `computer.task` | многошаговые задачи через Orchestrator (submit/status/list/cancel) | MEDIUM |
| `computer.agent` | автономное выполнение цели (LLM-декомпозиция или явные actions) | MEDIUM |
| `computer.vision` | описание изображения VLM / локальное сравнение кадров | LOW |
| `computer.video` | выборка кадров с таймстемпами и delta-детектом | LOW |
| `computer.approve` | разрешение HIGH_RISK/CRITICAL действий | MEDIUM |
| `computer.get_capabilities` | возможности CIE: режимы, executors, модели, contract_version | LOW |
| `computer.adapter` | application-адаптеры: list/invoke (notepad, blender) — invoke идёт через конвейер политики | MEDIUM (пол) |
| `computer.ui_events` | мониторинг системных UI-событий (WinEvent): start/stop/status/drain/clear | LOW |
| `computer.get_resource_usage` | память системы, метрики процесса (CPU%/RAM), top-N процессов, латентность операций | READ_ONLY |

## Быстрая проверка

```bash
python -m pytest plugins/computer_interaction/tests -q   # 164 passed, 11 skipped
CIE_UIA_TESTS=1 python -m pytest plugins/computer_interaction/tests -q  # 171 passed
CIE_UIA_TESTS=1 CIE_NATIVE_TESTS=1 python -m pytest plugins/computer_interaction/tests -q  # 177 passed
python plugins/computer_interaction/tests/smoke_e2e.py   # end-to-end через PluginManager (21 инструмент)
```

C# native runtime (Этап 1 ТЗ, native-слой):
```bash
cd plugins/computer_interaction/native/windows
dotnet build CIE.Windows/CIE.Windows.csproj -c Release   # net8.0-windows, 0 ошибок
# запуск: CIE.Windows.exe --pipe "\\.\pipe\kerniq.cie.x" (токен — env CIE_IPC_AUTH_TOKEN)
# кросс-рантайм-тесты: CIE_NATIVE_TESTS=1 python -m pytest .../test_native_runtime.py -q
```

Опциональные зависимости (плавно деградируют без них):
`uiautomation` (UIA-слой), `winrt-Windows.Media.Ocr` + `winrt-Windows.Graphics.Imaging`
+ `winrt-Windows.Storage.Streams` + `winrt-Windows.Globalization` (OCR),
`Pillow` (PNG/сравнение изображений). Токен LM Studio — только через переменную
окружения `LM_API_TOKEN` (никогда не хранится в файлах плагина).

## Архитектура

```
cie/
├── engine.py            # единый диспетчер: политика → аудит → блокировки → исполнение
├── contracts.py         # контракты данных (ActionSpec, ActionResult, сессии, окна, FSM-состояния)
├── config.py            # валидируемая конфигурация плагина
├── errors.py            # иерархия ошибок с машинными кодами
├── agent.py             # CIE Agent: LLM-декомпозиция goals → actions, execution loop
├── orchestrator.py      # Task FSM, фоновое исполнение, отмена, дедлайны
├── planner.py           # DAG-план (depends_on, циклы, топология)
├── verification/        # независимая проверка результатов (9 критериев)
├── recovery/            # retry-политика, backoff, запрет non-idempotent повторов
├── security/            # risk, policy (режимы), audit (JSONL), emergency stop
├── session/             # менеджер сессий, менеджер блокировок ресурсов
├── models/              # base (provider-контракт), registry (probe-возможности),
│   └── providers/       # router (приоритеты/fallback), openai_compat (LM Studio)
├── ipc/                 # JSON-RPC 2.0 поверх Named Pipe (protocol/server/client)
├── execution/           # win32 (ctypes), окна, мышь, клавиатура, буфер, процессы, semantic
├── perception/          # скриншоты (GDI), UIA, OCR, vision, video
├── adapters/            # application-адаптеры (notepad, blender) + реестр
└── webui/               # localhost-панель управления (stdlib HTTP)
```

Adapter methods surface as `adapter.<name>.<method>` action types: the engine
classifies each one in the risk table at init and registers declared resource
locks, so adapter calls pass through the same policy/audit/lock pipeline as
every other action.

Все координаты — физические пиксели экрана (процесс DPI-aware).
Политика по умолчанию: `assisted` (HIGH_RISK/CRITICAL требуют подтверждения).