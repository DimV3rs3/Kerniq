# CIE — IMPLEMENTATION PLAN

- [x] **Этап 0** — исследование Kerniq (Plugin API, ToolRegistry, MCP-адаптер,
      settings), карта зависимостей, архитектурные решения (DECISIONS.md).
- [x] **Этап 1** — Windows Runtime на ctypes: окна, мышь, клавиатура,
      буфер обмена, процессы, скриншоты (GDI). Сессии, блокировки ресурсов,
      политика, аудит, emergency stop.
- [x] **Этап 1b (IPC)** — Named Pipe + JSON-RPC 2.0 (protocol/server/client),
      byte-mode + length-prefix framing, auth-хендшейк, тесты roundtrip/отказ/остановка.
      Вынос execution за границу процесса — отложен до появления C# Runtime
      (IPC-контракт готов, клиент/сервер симметричны).
- [x] **Этап 2** — UIA3 (`uiautomation` как опциональная зависимость): поиск
      элементов (computer.find), дерево с лимитами (computer.inspect),
      Control Patterns (Value/Invoke/Toggle/ExpandCollapse/SelectionItem/Scroll),
      11 semantic-действий, живой сценарий ТЗ №1 (Блокнот).
      Отложено: мониторинг событий UI (AddAutomationEventHandler), фильтрация
      cloaked-окон (DWMWA_CLOAKED).
- [x] **Этап 3** — Orchestrator/Task FSM (валидируемая таблица переходов),
      Planner с DAG-зависимостями, Verification Engine (9 критериев),
      Recovery Engine (retry-budget, non-idempotent запрет).
- [x] **Этап 4** — MCP-поверхность: 18 инструментов computer.*, валидация
      входа до обращения к движку, contract_version в get_capabilities.
      Публикация через MCPServerAdapter — на стороне ядра (allow-list).
- [x] **Этап 5** — CIE Agent (системная инструкция, LLM-декомпозиция goals →
      actions, fallback на явные actions, MissingInformationError), computer.agent,
      execution loop через Orchestrator.
- [x] **Этап 6** — Model Router + Capability Registry (probe-верификация
      вместо заявленных возможностей), OpenAI-compatible провайдер (LM Studio),
      приоритеты/fallback/таймауты/параллельность; живая проверка малой модели
      (CIE_LLM_TESTS=1, LM_API_TOKEN из окружения). Qwen4-класс — та же
      OpenAI-совместимая поверхность; отдельный multimodal-прогон — при
      загрузке vision-модели.
- [x] **Этап 7** — OCR (Windows.Media.Ocr через winrt, bounding boxes,
      честный confidence=None), VLM-description через router, локальное
      попиксельное сравнение изображений (Pillow, без LLM). Visual grounding
      отложен: требует spatial-способной модели (probe ghiщает video/spatial
      в registry по факту).
- [x] **Этап 8** — Video: frame sampling через скриншоты (deadline-driven,
      timestamps, delta-детект, emergency-aware), опциональный ffmpeg-мультиплекс.
      Нативный видеоввод модели — зависит от backend, registry фиксирует факт.
- [x] **Этап 9** — стабилизация: конкурентные тесты (политики ×16 потоков,
      contention-локи, emergency-отмена задачи, изоляция сессий, валидация
      входа). Сценарии ТЗ 1–10: №1 (Блокнот) — живой тест; остальные покрыты
      unit/интеграционными тестами, полные e2e-прогоны — по мере появления
      целевых приложений (Blender и др.).
- [x] **Этап 10** — панель CIE: localhost stdlib HTTP (cie/webui/server.py):
      статус, задачи, сессии, аудит, approvals, модели + emergency-кнопки;
      actions()/run_action() для shell; настройки webui_*.

## Этапы 11–15 (расширение по инициативе разработчика, 2026-12-08)

Этапы 11–15 не определены исходным ТЗ; зафиксированы на основе остаточных
требований ТЗ (§3.2 мониторинг событий UI, §4.2 Application Adapters, §8.4
служебные инструменты, §13 мониторинг ресурсов, §16–17 acceptance).

- [x] **Этап 11 — Application Adapters**: фреймворк cie/adapters/ (base.py:
      ApplicationAdapter/AdapterRegistry/AdapterMethod с risk+locks);
      notepad-адаптер (open_file/launch/set_text/get_text/save/close, UIA
      ValuePattern); blender-адаптер (background CLI, graceful-деградация);
      action-типы adapter.<name>.<method> через конвейер политика/аудит/локи;
      computer.adapter (list/invoke); 11 unit + 2 живых гейт-теста.
- [x] **Этап 12 — UI event monitoring + cloaked-фильтрация**: SetWinEventHook
      (out-of-context, message-pump поток, ring buffer, фильтр по pid/окну/событию);
      DWMWA_CLOAKED в list_windows (+ WindowInfo.is_cloaked); computer.ui_events;
      8 unit + 3 живых гейт-теста. Особенности среды зафиксированы в
      COMPONENT_STATUS (CreateWindowExW AV, UnhookWinEvent, destroy pid=0).
- [x] **Этап 13 — Recovery/multi-session e2e**: сценарии ТЗ 7–9 реализованы в
      tests/test_scenarios_e2e.py (№7 — гейт CIE_UIA_TESTS, Блокнот убивается
      во время задачи; №8 — emergency-стоп последовательности; №9 — две
      параллельные сессии, локи сериализуют ввод, контексты изолированы);
      rollback-журнал файловых операций реализован (cie/recovery/rollback.py,
      tests/test_rollback.py — 13 тестов). Проверено: 163/170 passed.
- [x] **Этап 14 — Resource monitoring**: процессный CPU/RAM (GetProcessTimes,
      GetProcessMemoryInfo), системная память (GlobalMemoryStatusEx), латентность
      действий (engine.execute, все статусы) и скриншотов (LatencyTracker в
      ScreenshotService); computer.get_resource_usage (ТЗ §8.4, READ_ONLY);
      11 unit-тестов; smoke: 21 инструмент. OCR-латентность покрыта центральным
      замером действий; отдельный IPC-трекер — при выносе execution в C# Runtime.
- [x] **C# Windows native runtime (ТЗ этап 1, native-слой)** — MVP реализован:
      native/windows/CIE.Windows (.NET 8 console): JSON-RPC 2.0 поверх byte-mode
      named pipe + length-prefix framing, побайтово совместим с cie/ipc;
      25+ методов (окна, мышь, клавиатура, буфер, процессы); auth-хендшейк
      токеном из окружения; кросс-рантайм-тесты CIE_NATIVE_TESTS=1 (6/6).
      Следующий шаг: вынос execution Python→C# через этот канал + скриншоты
      в C# (GDI/DXGI) + UIA в C#.
- [ ] **Этап 15 — Acceptance**: прогон сценариев ТЗ §16 (1–10) что возможно в
      текущем окружении; docs/TEST_REPORT.md; финальная сверка критериев §17.