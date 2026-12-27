# CIE — SECURITY

## Режимы автономности

| Режим | READ_ONLY | LOW | MEDIUM | HIGH | CRITICAL |
|---|---|---|---|---|---|
| observer | ✅ | ❌ | ❌ | ❌ | ❌ |
| assisted | ✅ | ✅ | ✅ | approval | approval |
| autonomous | ✅ | ✅ | ✅ | ✅ (аудит) | approval |

Режим меняется только через настройки ядра (settings UI/CLI), не моделью.

## Механизмы

- **Risk classification** (`security/risk.py`): таблица типов действий,
  неизвестный тип = HIGH_RISK (fail-closed). Риск фиксируется движком на
  первом.evaluate; вызывающий не может его понизить.
- **Policy Engine** (`security/policy.py`): evaluate → allow / ApprovalRequired.
  Approval-запросы хранятся в политиках, разрешаются `computer.approve`.
- **Audit** (`security/audit.py`): JSONL в state_dir (`cie_audit.jsonl`) +
  кольцевой буфер в памяти; пишутся все действия, включая отклонённые,
  emergency stop и смену конфигурации.
- **Emergency Stop** (`security/emergency.py`): высший приоритет; отмена
  планирования/выполнения, освобождение удерживаемых клавиш и кнопок мыши,
  запись в аудит. Не зависит от ответа LLM.
- **Session isolation**: сессии логические; физический ввод координируется
  ResourceLockManager (keyboard/mouse/clipboard — эксклюзивны).

## Защита от prompt injection

Текст окон, буфера обмена, веб-страницы и документы — недоверенные **данные**.
Они не меняют системную инструкцию, политики и разрешения CIE. Политики
меняются только через settings ядра Kerniq.

## Запреты (соблюдаются на уровне кода)

- Нет повышения привилегий, обхода UAC и защищённых границ ОС.
- HIGH_RISK/CRITICAL не исполняются без разрешения политики.
- Буфер обмена: чтение логируется; чувствительное содержимое не извлекается
  автоматически.