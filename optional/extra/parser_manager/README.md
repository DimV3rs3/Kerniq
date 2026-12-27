# Parser Manager Plugin v2.0

**Модуль управления парсерами данных и фоновыми задачами для Kerniq**

Версия: 2.0.0 | Автор: Oleg | Лицензия: MIT

---

## Описание

Parser Manager — плагин для Kerniq, предоставляющий инфраструктуру для сбора, парсинга и обработки данных из интернета. Включает **5 встроенных парсеров**, работающих без внешних зависимостей, и систему управления задачами с фоновым планировщиком.

### Возможности

- **5 встроенных парсеров** — работают сразу после установки
- **Управление задачами** — запуск, отмена, отслеживание прогресса
- **Фоновый планировщик** — автоматический запуск по cron-расписанию
- **Персистентность** — сохранение конфигураций и результатов на диск
- **Proxy-поддержка** — обход блокировок через прокси-сервер
- **Отказоустойчивость** — обработка ошибок без падения плагина

---

## Встроенные парсеры

| Парсер | Назначение | Параметры |
|---|---|---|
| `web_crawler` | Обход сайта, извлечение ссылок и контента | url, max_pages, delay |
| `html_parser` | Парсинг одной HTML-страницы | url, extract_title, extract_headings, extract_links |
| `data_extractor` | Извлечение данных по regex-паттернам | content, patterns |
| `scheduled_crawler` | Мониторинг изменений на страницах | urls, check_interval |
| `proxy_crawler` | Краулинг через прокси-сервер | url, proxy_url, max_pages |

---

## Архитектура

```
parser_manager/
├── main.py                    # Ядро плагина: модели, хранилища, менеджеры, парсеры
├── tools/
│   └── __init__.py           # 10 инструментов для агента
├── manifest.toml             # Манифест плагина
└── README.md                 # Эта документация

parser_data/                    # Данные плагина (создаётся автоматически)
├── tasks/
│   └── tasks.json            # Задачи парсинга
├── parsers/
│   └── parsers.json          # Конфигурации парсеров
└── results/
    └── {task_id}.json        # Результаты выполнения
```

---

## Классовая структура

### 1. Data Models

#### `TaskStatus` (Enum)
Статусы задач: PENDING, RUNNING, COMPLETED, FAILED, CANCELLED

#### `CrawlStats`
Статистика краулинга: страницы, ссылки, данные, байты, время

#### `ParseTask`
Задача парсинга: ID, парсер, статус, время, прогресс, результат

#### `ParserConfig`
Конфигурация парсера: ID, имя, описание, расписание, параметры, прокси

### 2. Storage Layer

#### `TaskStorage`
Хранение задач в JSON с потокобезопасностью (threading.Lock)

#### `ParserConfigStorage`
Хранение конфигураций парсеров в JSON с атомарной записью

### 3. Built-in Parsers

Все парсеры реализованы как `async def parse(config, params)` и используют только стандартную библиотеку Python:

- `_extract_http()` — HTTP-запрос через urllib с поддержкой прокси
- `_safe_html_parse()` — парсинг HTML через regex (без BeautifulSoup)
- `_normalize_url()` — нормализация относительных URL
- `_is_same_domain()` — проверка домена для ограничения краулинга

### 4. ParserManager

Центральный менеджер: регистрация парсеров, запуск задач, планировщик

### 5. PluginImpl

Главный класс плагина: инициализация, регистрация инструментов, запуск планировщика

---

## Инструменты (10 штук)

| Инструмент | ID | Назначение |
|---|---|---|
| RegisterParserTool | `parser_register` | Регистрация нового парсера |
| RemoveParserTool | `parser_remove_parser` | Удаление парсера |
| StartTaskTool | `parser_start_task` | Запуск задачи парсинга |
| CancelTaskTool | `parser_cancel_task` | Отмена задачи |
| ListTasksTool | `parser_list_tasks` | Список задач с фильтрацией |
| GetTaskStatusTool | `parser_task_status` | Статус конкретной задачи |
| ListParsersTool | `parser_list_parsers` | Список всех парсеров |
| **ListBuiltinParsersTool** | `parser_list_builtin` | Список встроенных парсеров |
| ScheduleTaskTool | `parser_schedule_task` | Настройка cron-расписания |
| **GetTaskResultTool** | `parser_get_result` | Получение результата задачи |

---

## Примеры использования

### 1. Парсинг одной страницы

```
# Использовать встроенный html_parser
start_parsing_task(
    parser_id="html_parser",
    params={
        "url": "https://example.com",
        "extract_title": true,
        "extract_headings": true,
        "extract_links": true
    }
)
```

### 2. Краулинг сайта

```
# Использовать встроенный web_crawler
start_parsing_task(
    parser_id="web_crawler",
    params={
        "url": "https://example.com",
        "max_pages": 5,
        "delay": 1.0,
        "extract_links": true,
        "extract_text": true
    }
)
```

### 3. Извлечение данных по паттернам

```
start_parsing_task(
    parser_id="data_extractor",
    params={
        "content": "<html>...</html>",
        "patterns": {
            "emails": "[\\w\\.-]+@[\\w\\.-]+\\.\\w+",
            "phones": "[\\+]?[78][\\s\\-]?\\(?\\d{3}\\)?[\\s\\-]?\\d{3}[\\s\\-]?\\d{2}[\\s\\-]?\\d{2}"
        }
    }
)
```

### 4. Мониторинг изменений

```
start_parsing_task(
    parser_id="scheduled_crawler",
    params={
        "urls": ["https://site1.com", "https://site2.com"],
        "check_interval": 3600,
        "save_hashes": true
    }
)
```

### 5. Краулинг через прокси

```
start_parsing_task(
    parser_id="proxy_crawler",
    params={
        "url": "https://example.com",
        "proxy_url": "http://user:pass@proxy:8080",
        "max_pages": 10
    }
)
```

### 6. Регистрация собственного парсера

```
register_parser(
    parser_id="my_custom_parser",
    name="My Custom Parser",
    description="Custom parser for specific site",
    max_pages=20,
    delay=2.0
)
```

### 7. Настройка расписания

```
schedule_parsing_task(
    parser_id="web_crawler",
    cron_expression="0 9 * * 1-5"  # Пн-Пт в 9:00
)
```

---

## Жизненный цикл задачи

```
PENDING → RUNNING → COMPLETED
            ↓         ↓
        CANCELLED  FAILED
```

1. **PENDING** — задача создана
2. **RUNNING** — задача выполняется, прогресс обновляется
3. **COMPLETED** — задача завершена, результат сохранён в файл
4. **FAILED** — ошибка при выполнении
5. **CANCELLED** — задача отменена вручную

---

## Фоновый планировщик

Планировщик запускается автоматически при инициализации плагина:

- Проверяет расписание каждые 60 секунд
- Поддерживает cron-выражения: `"0 * * * *"` (каждый час)
- Поддерживает ISO-даты: `"2024-12-31T23:59:59"` (одноразовый запуск)
- Защита от повторного запуска в одном часовом блоке

---

## Безопасность

- Все HTTP-запросы используют стандартный urllib (без внешних зависимостей)
- Proxy-поддержка для обхода блокировок
- Ограничение краулинга одним доменом (same-domain check)
- Максимальный размер контента не ограничен (можно настроить)
- Секреты (пароли прокси) не логируются

---

## Зависимости

**Только стандартная библиотека Python:**
- asyncio — асинхронность
- json — сериализация
- uuid — генерация ID
- hashlib — хеширование
- re — регулярные выражения
- ssl — HTTPS
- urllib — HTTP-запросы
- threading — потокобезопасность
- dataclasses — модели данных

**Никаких внешних зависимостей не требуется!**

---

## Структура данных

### tasks.json
```json
[
  {
    "task_id": "uuid",
    "parser_id": "html_parser",
    "status": "completed",
    "created_at": "2024-01-01T00:00:00",
    "started_at": "2024-01-01T00:00:01",
    "completed_at": "2024-01-01T00:00:05",
    "progress": 100.0,
    "result_path": "./parser_data/results/uuid.json",
    "stats": {
      "pages_visited": 1,
      "links_found": 15,
      "bytes_downloaded": 45000,
      "elapsed_seconds": 4.2
    }
  }
]
```

### parsers.json
```json
[
  {
    "parser_id": "html_parser",
    "name": "Html Parser",
    "description": "Built-in HTML parser",
    "enabled": true,
    "max_pages": 10,
    "delay_between_requests": 1.0,
    "use_proxy": false
  }
]
```

---

## Отладка

### Проверка работоспособности

1. Запустить `list_builtin_parsers` — должны появиться 5 парсеров
2. Запустить `start_parsing_task` с `html_parser` и тестовым URL
3. Проверить `get_parsing_task_status` — статус должен быть COMPLETED
4. Проверить `get_parsing_task_result` — должны быть данные страницы

### Типичные ошибки

| Ошибка | Причина | Решение |
|---|---|---|
| Parser not found | Неверный parser_id | Проверить список через list_registered_parsers |
| Task not found | Неверный task_id | Проверить через list_parsing_tasks |
| Plugin not initialized | Ошибка инициализации | Проверить логи ядра Kerniq |
| URL blocked | Сайт блокирует urllib | Использовать proxy_crawler |

---

## Планы развития

- [ ] Интеграция с web_search и fetch_url Kerniq
- [ ] Поддержка JavaScript-рендеринга (Playwright)
- [ ] Больше встроенных парсеров для конкретных сайтов
- [ ] Веб-интерфейс для управления задачами
- [ ] Экспорт результатов в DOCX/PDF
- [ ] Поддержка OAuth-авторизации для источников

---

## Лицензия

MIT License

Автор: Oleg
