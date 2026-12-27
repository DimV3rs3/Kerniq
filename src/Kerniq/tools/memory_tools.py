"""Инструменты для работы с памятью Kerniq."""

from __future__ import annotations

import time
from typing import Any, Optional

from Kerniq.interfaces.tools import Tool
from Kerniq.memory.manager import MemoryManager


class MemoryListChatsTool(Tool):
    """Список чатов со сводками."""

    tool_id = "memory_list_chats"
    name = "memory_list_chats"
    description = (
        "Список чатов с краткими сводками. "
        "Возвращает chat_id, title, summary, last_used_at для каждого чата. "
        "Используйте для поиска контекста из других чатов."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Максимальное количество чатов (по умолчанию 20)",
            },
            "status": {
                "type": "string",
                "description": "Фильтр по статусу: выполнено, частично, заблокировано",
            },
        },
        "required": [],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        limit = kwargs.get("limit", 20)
        status_filter = kwargs.get("status")
        summaries = self.memory.summary_gen.list_summaries()
        if status_filter:
            summaries = [s for s in summaries if s.get("status") == status_filter]
        result = []
        for s in summaries[:limit]:
            result.append({
                "chat_id": s["chat_id"],
                "title": s.get("title", ""),
                "summary": s.get("summary_text", "")[:200],
                "status": s.get("status", ""),
                "last_used_at": s.get("last_used_at", 0),
                "tokens_count": s.get("tokens_count", 0),
            })
        return {"chats": result, "total": len(summaries)}


class MemoryReadChatTool(Tool):
    """Прочитать полный чат по ID."""

    tool_id = "memory_read_chat"
    name = "memory_read_chat"
    description = (
        "Прочитать полный чат по ID. Доступ зависит от уровня доступа: "
        "уровень 1 — только сводки, уровень 2 — последние N сообщений, "
        "уровень 3 — полный доступ ко всем сообщениям."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "chat_id": {
                "type": "string",
                "description": "ID чата для чтения",
            },
            "limit_messages": {
                "type": "integer",
                "description": "Ограничение количества сообщений (для уровня 2)",
            },
        },
        "required": ["chat_id"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager, chat_log):
        self.memory = memory_manager
        self.chat_log = chat_log

    def execute(self, **kwargs) -> dict:
        chat_id = kwargs.get("chat_id")
        if not chat_id:
            return {"error": "chat_id обязателен"}
        level = self.memory.get_full_access_level()
        if level == 1:
            summary = self.memory.summary_gen.get_summary(chat_id)
            if not summary:
                return {"error": f"Сводка для чата {chat_id} не найдена"}
            return {"chat_id": chat_id, "type": "summary", "data": summary}
        # Уровень 2 и 3 — читаем из chat_log
        snapshot = self.chat_log.snapshot(chat_id)
        if not snapshot.get("messages"):
            return {"error": f"Чат {chat_id} не найден"}
        messages = snapshot.get("messages", [])
        if level == 2:
            limit = kwargs.get("limit_messages", 50)
            messages = messages[-limit:]
        return {
            "chat_id": chat_id,
            "type": "full" if level == 3 else "partial",
            "messages": messages,
            "done": snapshot.get("done", False),
        }


class MemorySearchChatsTool(Tool):
    """Поиск по сводкам и содержимому чатов."""

    tool_id = "memory_search_chats"
    name = "memory_search_chats"
    description = (
        "Поиск по сводкам чатов. Ищет по chat_id, тексту сводки и заголовку."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Поисковый запрос",
            },
            "limit": {
                "type": "integer",
                "description": "Максимальное количество результатов (по умолчанию 10)",
            },
        },
        "required": ["query"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        query = kwargs.get("query", "")
        limit = kwargs.get("limit", 10)
        results = self.memory.summary_gen.search_summaries(query)
        return {
            "query": query,
            "results": results[:limit],
            "total": len(results),
        }


class MemoryReadUserTool(Tool):
    """Прочитать всю пользовательскую память."""

    tool_id = "memory_read_user"
    name = "memory_read_user"
    description = (
        "Прочитать всю пользовательскую память: предпочтения, требования, "
        "привычки и пользовательские параметры."
    )
    input_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        return self.memory.user_mem.read_all()


class MemoryAddRequirementTool(Tool):
    """Добавить требование."""

    tool_id = "memory_add_requirement"
    name = "memory_add_requirement"
    description = (
        "Добавить новое требование пользователя. "
        "Требования — это постоянные правила, которые модель должна учитывать."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Текст требования",
            },
            "category": {
                "type": "string",
                "description": "Категория: code, style, workflow, security, general",
            },
        },
        "required": ["text"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        text = kwargs.get("text", "")
        category = kwargs.get("category", "general")
        if not text:
            return {"error": "text обязателен"}
        req = self.memory.user_mem.add_requirement(text, category)
        return {"success": True, "requirement": req}


class MemoryUpdateRequirementTool(Tool):
    """Обновить требование."""

    tool_id = "memory_update_requirement"
    name = "memory_update_requirement"
    description = (
        "Обновить существующее требование по ID."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "description": "ID требования",
            },
            "text": {
                "type": "string",
                "description": "Новый текст требования",
            },
            "category": {
                "type": "string",
                "description": "Новая категория",
            },
            "active": {
                "type": "boolean",
                "description": "Активно ли требование",
            },
        },
        "required": ["id"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        req_id = kwargs.get("id")
        if not req_id:
            return {"error": "id обязателен"}
        fields = {k: v for k, v in kwargs.items() if k != "id"}
        req = self.memory.user_mem.update_requirement(req_id, **fields)
        if req:
            return {"success": True, "requirement": req}
        return {"error": f"Требование {req_id} не найдено"}


class MemoryDeleteRequirementTool(Tool):
    """Удалить требование."""

    tool_id = "memory_delete_requirement"
    name = "memory_delete_requirement"
    description = "Удалить требование по ID."
    input_schema = {
        "type": "object",
        "properties": {
            "id": {
                "type": "string",
                "description": "ID требования",
            },
        },
        "required": ["id"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        req_id = kwargs.get("id")
        if not req_id:
            return {"error": "id обязателен"}
        if self.memory.user_mem.delete_requirement(req_id):
            return {"success": True}
        return {"error": f"Требование {req_id} не найдено"}


class MemoryAddPreferenceTool(Tool):
    """Добавить предпочтение."""

    tool_id = "memory_add_preference"
    name = "memory_add_preference"
    description = (
        "Добавить или обновить предпочтение пользователя. "
        "Предпочтения — это постоянные настройки: язык, стиль кода и т.д."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Ключ предпочтения (email, language, timezone, code_style)",
            },
            "value": {
                "type": "string",
                "description": "Значение предпочтения",
            },
        },
        "required": ["key", "value"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        key = kwargs.get("key")
        value = kwargs.get("value")
        if not key or not value:
            return {"error": "key и value обязательны"}
        self.memory.user_mem.set_preference(key, value)
        return {"success": True, "preference": {"key": key, "value": value}}


class MemoryAddCustomParameterTool(Tool):
    """Добавить пользовательский параметр."""

    tool_id = "memory_add_custom_parameter"
    name = "memory_add_custom_parameter"
    description = (
        "Добавить пользовательский параметр. "
        "Параметры — это произвольные пары ключ-значение для хранения контекста."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Ключ параметра",
            },
            "value": {
                "type": "string",
                "description": "Значение параметра",
            },
            "description": {
                "type": "string",
                "description": "Описание параметра",
            },
        },
        "required": ["key", "value"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        key = kwargs.get("key")
        value = kwargs.get("value")
        if not key or not value:
            return {"error": "key и value обязательны"}
        param = self.memory.user_mem.add_custom_parameter(
            key, value, kwargs.get("description", "")
        )
        return {"success": True, "parameter": param}


class MemorySuggestSaveTool(Tool):
    """Предложить сохранить извлечённые данные."""

    tool_id = "memory_suggest_save"
    name = "memory_suggest_save"
    description = (
        "Предложить пользователю сохранить извлечённые данные из разговора. "
        "Модель использует этот инструмент для предложения сохранить требования, "
        "предпочтения или привычки."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "suggestions": {
                "type": "array",
                "description": "Список предложений для сохранения",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": ["requirement", "preference", "habit", "parameter"],
                        },
                        "text": {
                            "type": "string",
                            "description": "Текст или ключ",
                        },
                        "value": {
                            "type": "string",
                            "description": "Значение (для preference/parameter)",
                        },
                        "category": {
                            "type": "string",
                            "description": "Категория (для requirement)",
                        },
                    },
                    "required": ["type", "text"],
                },
            },
        },
        "required": ["suggestions"],
    }
    agent_visible = True

    def __init__(self, memory_manager: MemoryManager):
        self.memory = memory_manager

    def execute(self, **kwargs) -> dict:
        suggestions = kwargs.get("suggestions", [])
        saved = []
        for s in suggestions:
            stype = s.get("type")
            text = s.get("text", "")
            if stype == "requirement":
                req = self.memory.user_mem.add_requirement(
                    text, s.get("category", "general")
                )
                saved.append({"type": "requirement", "id": req["id"]})
            elif stype == "preference":
                self.memory.user_mem.set_preference(text, s.get("value", ""))
                saved.append({"type": "preference", "key": text})
            elif stype == "habit":
                habit = self.memory.user_mem.add_habit(text, s.get("context", ""))
                saved.append({"type": "habit", "id": habit["id"]})
            elif stype == "parameter":
                param = self.memory.user_mem.add_custom_parameter(
                    text, s.get("value", ""), s.get("description", "")
                )
                saved.append({"type": "parameter", "id": param["id"]})
        return {"success": True, "saved": saved, "total": len(saved)}


def register_memory_tools(
    registry,
    memory_manager: MemoryManager,
    chat_log,
) -> None:
    """Регистрирует инструменты памяти в реестре."""
    tools = [
        MemoryListChatsTool(memory_manager),
        MemoryReadChatTool(memory_manager, chat_log),
        MemorySearchChatsTool(memory_manager),
        MemoryReadUserTool(memory_manager),
        MemoryAddRequirementTool(memory_manager),
        MemoryUpdateRequirementTool(memory_manager),
        MemoryDeleteRequirementTool(memory_manager),
        MemoryAddPreferenceTool(memory_manager),
        MemoryAddCustomParameterTool(memory_manager),
        MemorySuggestSaveTool(memory_manager),
    ]
    for tool in tools:
        registry.register_tool(tool)
