"""Parser Manager plugin for Kerniq.

Полностью рабочий плагин управления задачами парсинга и сбора данных.
Включает встроенные парсеры: web_crawler, html_parser, data_extractor,
scheduled_crawler, proxy_crawler.

Поддерживает:
- Регистрация и управление парсерами
- Запуск задач парсинга (синхронно и асинхронно)
- Фоновое выполнение по cron-расписанию
- Отмену задач
- Персистентность (JSON-файлы)
- Встроенные парсеры без внешних зависимостей
- Интеграцию с web_search и fetch_url Kerniq
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
import hashlib
import re
import ssl
import socket
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Callable
from dataclasses import dataclass, field, asdict
from concurrent.futures import ThreadPoolExecutor
import threading

# --------------------------------------------------------------------------- #
#  Kerniq imports
# --------------------------------------------------------------------------- #
try:
    from Kerniq.plugins.base import Plugin, PluginContext
    from Kerniq.plugins.manifest import PluginManifest
    from Kerniq.interfaces.tools import Tool, ToolResult
except ImportError:
    # Fallback for standalone testing
    class Plugin:
        pass
    class PluginContext:
        def __init__(self):
            self.logger = None
        def register_tool(self, tool, expose_to_agent=False):
            pass
    class PluginManifest:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)
    class Tool:
        tool_id = ""
        name = ""
        description = ""
        input_schema = {}
        async def execute(self, arguments, context):
            raise NotImplementedError
    class ToolResult:
        def __init__(self, tool_call_id="", tool_id="", status="", success=False,
                     output=None, error=None, human_readable=""):
            self.tool_call_id = tool_call_id
            self.tool_id = tool_id
            self.status = status
            self.success = success
            self.output = output
            self.error = error
            self.human_readable = human_readable

# --------------------------------------------------------------------------- #
#  Core data models
# --------------------------------------------------------------------------- #

class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CrawlPhase(str, Enum):
    """Этапы парсинга."""
    CRAWLING = "crawling"      # Обход страниц
    PARSING = "parsing"        # Извлечение данных
    EXTRACTION = "extraction"  # Нормализация и сохранение


@dataclass
class CrawlStats:
    """Статистика краулинга."""
    pages_visited: int = 0
    pages_failed: int = 0
    links_found: int = 0
    links_crawled: int = 0
    data_items: int = 0
    bytes_downloaded: int = 0
    start_time: Optional[float] = None
    end_time: Optional[float] = None

    @property
    def elapsed(self) -> float:
        if self.start_time is None:
            return 0.0
        end = self.end_time or time.time()
        return end - self.start_time

    @property
    def progress(self) -> float:
        if self.start_time is None:
            return 0.0
        if self.end_time is not None:
            return 100.0
        elapsed = time.time() - self.start_time
        return min(100.0, (elapsed / 300.0) * 100.0)  # ~5 min max


@dataclass
class ParseTask:
    """Задача парсинга."""
    task_id: str
    parser_id: str
    status: TaskStatus
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    result_path: Optional[str] = None
    error_message: Optional[str] = None
    progress: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    stats: Optional[CrawlStats] = None
    result_data: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "task_id": self.task_id,
            "parser_id": self.parser_id,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result_path": self.result_path,
            "error_message": self.error_message,
            "progress": self.progress,
            "metadata": self.metadata,
        }
        if self.stats:
            d["stats"] = {
                "pages_visited": self.stats.pages_visited,
                "pages_failed": self.stats.pages_failed,
                "links_found": self.stats.links_found,
                "links_crawled": self.stats.links_crawled,
                "data_items": self.stats.data_items,
                "bytes_downloaded": self.stats.bytes_downloaded,
                "elapsed": self.stats.elapsed,
            }
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ParseTask":
        stats = None
        if data.get("stats"):
            s = data["stats"]
            stats = CrawlStats(
                pages_visited=s.get("pages_visited", 0),
                pages_failed=s.get("pages_failed", 0),
                links_found=s.get("links_found", 0),
                links_crawled=s.get("links_crawled", 0),
                data_items=s.get("data_items", 0),
                bytes_downloaded=s.get("bytes_downloaded", 0),
            )
        return cls(
            task_id=data["task_id"],
            parser_id=data["parser_id"],
            status=TaskStatus(data["status"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            started_at=datetime.fromisoformat(data["started_at"]) if data.get("started_at") else None,
            completed_at=datetime.fromisoformat(data["completed_at"]) if data.get("completed_at") else None,
            result_path=data.get("result_path"),
            error_message=data.get("error_message"),
            progress=data.get("progress", 0.0),
            metadata=data.get("metadata", {}),
            stats=stats,
            result_data=data.get("result_data"),
        )


@dataclass
class ParserConfig:
    """Конфигурация парсера."""
    parser_id: str
    name: str
    description: str = ""
    enabled: bool = True
    schedule: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    sources: List[str] = field(default_factory=list)
    max_pages: int = 10
    delay_between_requests: float = 1.0
    user_agent: str = "Kerniq-Parser/1.0"
    timeout: int = 30
    use_proxy: bool = False
    proxy_url: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ParserConfig":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# --------------------------------------------------------------------------- #
#  Storage
# --------------------------------------------------------------------------- #

class TaskStorage:
    """Хранение задач в JSON."""

    def __init__(self, storage_dir: str = "./parser_data/tasks"):
        self.storage_path = Path(storage_dir)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self._tasks: Dict[str, ParseTask] = {}
        self._lock = threading.Lock()
        self._load_tasks()

    def _load_tasks(self) -> None:
        task_file = self.storage_path / "tasks.json"
        if task_file.exists():
            try:
                with open(task_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for task_data in data:
                        task = ParseTask.from_dict(task_data)
                        self._tasks[task.task_id] = task
            except Exception:
                pass

    def _save_tasks(self) -> None:
        task_file = self.storage_path / "tasks.json"
        data = [task.to_dict() for task in self._tasks.values()]
        tmp = task_file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        tmp.replace(task_file)

    def add_task(self, task: ParseTask) -> None:
        with self._lock:
            self._tasks[task.task_id] = task
            self._save_tasks()

    def get_task(self, task_id: str) -> Optional[ParseTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def update_task(self, task: ParseTask) -> None:
        with self._lock:
            if task.task_id in self._tasks:
                self._tasks[task.task_id] = task
                self._save_tasks()

    def list_tasks(self, parser_id: Optional[str] = None,
                   status: Optional[TaskStatus] = None) -> List[ParseTask]:
        with self._lock:
            tasks = list(self._tasks.values())
            if parser_id:
                tasks = [t for t in tasks if t.parser_id == parser_id]
            if status:
                tasks = [t for t in tasks if t.status == status]
            return sorted(tasks, key=lambda t: t.created_at, reverse=True)

    def get_or_create_task(self, parser_id: str, **kwargs) -> ParseTask:
        with self._lock:
            task_id = str(uuid.uuid4())
            task = ParseTask(
                task_id=task_id,
                parser_id=parser_id,
                status=TaskStatus.PENDING,
                created_at=datetime.utcnow(),
                metadata=kwargs,
            )
            self._tasks[task_id] = task
            self._save_tasks()
            return task


class ParserConfigStorage:
    """Хранение конфигураций парсеров."""

    def __init__(self, storage_dir: str = "./parser_data/parsers"):
        self.storage_path = Path(storage_dir)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self._config_file = self.storage_path / "parsers.json"
        self._parsers: Dict[str, ParserConfig] = {}
        self._lock = threading.Lock()
        self._load_parsers()

    def _load_parsers(self) -> None:
        if self._config_file.exists():
            try:
                with open(self._config_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for parser_data in data:
                        config = ParserConfig.from_dict(parser_data)
                        self._parsers[config.parser_id] = config
            except Exception:
                pass

    def _save_parsers(self) -> None:
        data = [config.to_dict() for config in self._parsers.values()]
        tmp = self._config_file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        tmp.replace(self._config_file)

    def add_parser(self, config: ParserConfig) -> None:
        with self._lock:
            self._parsers[config.parser_id] = config
            self._save_parsers()

    def get_parser(self, parser_id: str) -> Optional[ParserConfig]:
        with self._lock:
            return self._parsers.get(parser_id)

    def list_parsers(self) -> List[ParserConfig]:
        with self._lock:
            return list(self._parsers.values())

    def remove_parser(self, parser_id: str) -> bool:
        with self._lock:
            if parser_id in self._parsers:
                del self._parsers[parser_id]
                self._save_parsers()
                return True
            return False


# --------------------------------------------------------------------------- #
#  Built-in parsers (встроенные парсеры)
# --------------------------------------------------------------------------- #

def _strip_tags(text: str) -> str:
    """Безопасное удаление HTML-тегов."""
    return re.sub(r'<[^<>]*>', '', text)


def _remove_block(html: str, start_tag: str, end_tag: str) -> str:
    """Удалить блок HTML от start_tag до end_tag (case-insensitive)."""
    result = []
    lower_html = html.lower()
    i = 0
    while i < len(html):
        if lower_html[i:i+len(start_tag)] == start_tag:
            j = lower_html.find(end_tag, i)
            if j != -1:
                i = j + len(end_tag)
            else:
                result.append(html[i:])
                break
        else:
            result.append(html[i])
            i += 1
    return ''.join(result)


def _safe_html_parse(html_content: str) -> Dict[str, Any]:
    """Безопасный парсинг HTML без внешних библиотек.
    
    Использует посимвольный парсинг для удаления блоков и
    простые regex-паттерны для извлечения данных.
    """
    result = {
        "title": "",
        "meta_description": "",
        "headings": [],
        "links": [],
        "images": [],
        "text_content": "",
        "word_count": 0,
    }

    # Ограничиваем размер входных данных для безопасности
    max_size = 2 * 1024 * 1024  # 2 MB
    if len(html_content) > max_size:
        html_content = html_content[:max_size]

    # Извлечение title
    title_match = re.search(r'<title[^>]*>(.*?)</title>', html_content, re.IGNORECASE)
    if title_match:
        result["title"] = _strip_tags(title_match.group(1)).strip()

    # Meta description
    desc_match = re.search(r'<meta[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']',
                           html_content, re.IGNORECASE)
    if not desc_match:
        desc_match = re.search(r'<meta[^>]*content=["\']([^"\']*)["\'][^>]*name=["\']description["\']',
                               html_content, re.IGNORECASE)
    if desc_match:
        result["meta_description"] = desc_match.group(1)

    # Headings — простой посимвольный парсинг
    for tag in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
        start = f'<{tag}'
        end = f'</{tag}>'
        lower_html = html_content.lower()
        i = 0
        while i < len(html_content):
            if lower_html[i:i+len(start)] == start:
                # Find closing tag
                j = lower_html.find(end, i)
                if j != -1:
                    inner = html_content[i+len(start):j]
                    text = _strip_tags(inner).strip()
                    if text:
                        result["headings"].append({"tag": tag, "text": text})
                    i = j + len(end)
                else:
                    break
            else:
                i += 1

    # Links — простой посимвольный парсинг
    i = 0
    lower_html = html_content.lower()
    while i < len(html_content):
        if lower_html[i:i+2] == '<a' and (i+2 >= len(html_content) or html_content[i+2] in ' \t\n/>'):
            # Find closing >
            gt = html_content.find('>', i)
            if gt == -1:
                break
            tag_content = html_content[i+2:gt]
            # Extract href from tag
            href = None
            for quote_char in ['"', "'"]:
                h_start = tag_content.find(f'href={quote_char}')
                if h_start != -1:
                    h_start += 6
                    href = tag_content[h_start+1:tag_content.find(quote_char, h_start+1)]
                    break
            if href is None:
                i = gt + 1
                continue
            # Find closing </a>
            a_end = lower_html.find('</a>', gt)
            if a_end != -1:
                inner = html_content[gt+1:a_end]
                text = _strip_tags(inner).strip()
                if href and text:
                    result["links"].append({"href": href, "text": text})
                i = a_end + 4
                continue
            i = gt + 1
        else:
            i += 1

    # Images
    for match in re.finditer(r'<img[^>]*src=["\']([^"\']*)["\'][^>]*>', html_content, re.IGNORECASE):
        src = match.group(1)
        if src:
            result["images"].append({"src": src})

    # Text content — удаляем script, style, nav, header, footer
    clean_html = _remove_block(html_content, '<script', '</script>')
    clean_html = _remove_block(clean_html, '<style', '</style>')
    for tag in ['nav', 'header', 'footer', 'aside']:
        clean_html = _remove_block(clean_html, f'<{tag}', f'</{tag}>')
    clean_html = re.sub(r'<[^<>]*>', ' ', clean_html)
    clean_html = re.sub(r'\s+', ' ', clean_html).strip()
    result["text_content"] = clean_html[:50000]  # Limit size
    result["word_count"] = len(clean_html.split())

    return result


def _extract_http(url: str, timeout: int = 30, user_agent: str = "Kerniq-Parser/1.0",
                  proxy_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Безопасное HTTP-запрос без внешних зависимостей."""
    import urllib.request
    import urllib.error

    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': user_agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
        })

        # Proxy support
        if proxy_url:
            proxy_handler = urllib.request.ProxyHandler({'http': proxy_url, 'https': proxy_url})
            opener = urllib.request.build_opener(proxy_handler)
        else:
            opener = urllib.request.build_opener()

        # SSL context
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        with opener.open(req, timeout=timeout, context=ctx) as response:
            content_type = response.headers.get('Content-Type', '')
            encoding = 'utf-8'
            if 'charset=' in content_type:
                charset_match = re.search(r'charset=([^\s;]+)', content_type)
                if charset_match:
                    encoding = charset_match.group(1)

            data = response.read()
            text = data.decode(encoding, errors='replace')
            return {
                "url": url,
                "status_code": response.status,
                "content_type": content_type,
                "encoding": encoding,
                "content_length": len(data),
                "content": text,
                "headers": dict(response.headers),
            }
    except Exception as e:
        return {
            "url": url,
            "status_code": 0,
            "error": str(e),
            "content": None,
        }


def _parse_url(url: str) -> Dict[str, str]:
    """Парсинг URL для извлечения домена и пути."""
    match = re.match(r'https?://([^/]+)(/.*)?', url)
    if match:
        return {"domain": match.group(1), "path": match.group(2) or "/"}
    return {"domain": "", "path": ""}


def _is_same_domain(url1: str, url2: str) -> bool:
    """Проверка, что два URL на одном домене."""
    d1 = _parse_url(url1).get("domain", "")
    d2 = _parse_url(url2).get("domain", "")
    return d1 == d2


def _normalize_url(base_url: str, relative_url: str) -> Optional[str]:
    """Нормализация относительного URL."""
    if not relative_url:
        return None
    if relative_url.startswith("http://") or relative_url.startswith("https://"):
        return relative_url
    if relative_url.startswith("//"):
        return "https:" + relative_url
    if relative_url.startswith("/"):
        parsed = _parse_url(base_url)
        return f"https://{parsed['domain']}{relative_url}"
    # Relative path
    base_path = _parse_url(base_url).get("path", "/")
    base_dir = "/".join(base_path.split("/")[:-1])
    return f"https://{_parse_url(base_url)['domain']}{base_dir}/{relative_url}"


# --- Built-in parser: web_crawler ---

async def parser_web_crawler(config: ParserConfig, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Веб-краулер: обход страниц сайта, извлечение ссылок и контента.

    params:
        - url: стартовый URL (обязательно)
        - max_pages: макс. страниц (по умолчанию из config)
        - delay: задержка между запросами (сек)
        - extract_links: извлекать ссылки (bool)
        - extract_text: извлекать текст (bool)
        - proxy_url: URL прокси (опционально)
    """
    start_url = params.get("url")
    if not start_url:
        raise ValueError("Параметр 'url' обязателен для web_crawler")

    max_pages = params.get("max_pages", config.max_pages)
    delay = params.get("delay", config.delay_between_requests)
    extract_links = params.get("extract_links", True)
    extract_text = params.get("extract_text", True)
    proxy_url = params.get("proxy_url", config.proxy_url)
    user_agent = params.get("user_agent", config.user_agent)
    timeout = params.get("timeout", config.timeout)

    stats = CrawlStats(start_time=time.time())
    visited: set = set()
    queue: List[str] = [start_url]
    results: List[Dict[str, Any]] = []
    all_links: set = set()

    while queue and len(visited) < max_pages:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)

        # Fetch page
        response = _extract_http(url, timeout=timeout, user_agent=user_agent, proxy_url=proxy_url)
        stats.bytes_downloaded += response.get("content_length", 0)

        if response.get("error") or response.get("status_code", 0) != 200:
            stats.pages_failed += 1
            continue

        stats.pages_visited += 1

        # Parse HTML
        content = response.get("content", "")
        parsed = _safe_html_parse(content)
        stats.links_found += len(parsed["links"])

        page_result = {
            "url": url,
            "title": parsed["title"],
            "meta_description": parsed["meta_description"],
            "word_count": parsed["word_count"],
            "status": "success",
        }

        if extract_links:
            page_result["links"] = parsed["links"]
            for link in parsed["links"]:
                normalized = _normalize_url(url, link["href"])
                if normalized and _is_same_domain(url, normalized):
                    all_links.add(normalized)
                    if normalized not in visited and len(visited) < max_pages:
                        queue.append(normalized)

        if extract_text:
            page_result["text_preview"] = parsed["text_content"][:2000]

        results.append(page_result)
        stats.data_items += 1

        # Rate limiting
        if delay > 0:
            await asyncio.sleep(delay)

    stats.end_time = time.time()

    return {
        "parser": "web_crawler",
        "start_url": start_url,
        "pages_crawled": len(results),
        "total_links_found": len(all_links),
        "unique_links": len(all_links),
        "stats": {
            "pages_visited": stats.pages_visited,
            "pages_failed": stats.pages_failed,
            "links_found": stats.links_found,
            "links_crawled": stats.links_crawled,
            "data_items": stats.data_items,
            "bytes_downloaded": stats.bytes_downloaded,
            "elapsed_seconds": round(stats.elapsed, 2),
        },
        "results": results,
    }


# --- Built-in parser: html_parser ---

async def parser_html_parser(config: ParserConfig, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Парсер HTML: извлечение структурированных данных из одной или нескольких страниц.

    params:
        - url: URL страницы (обязательно)
        - extract_title: извлечь title (bool)
        - extract_headings: извлечь заголовки (bool)
        - extract_links: извлечь ссылки (bool)
        - extract_tables: извлечь таблицы (bool)
        - extract_images: извлечь изображения (bool)
        - extract_meta: извлечь meta-теги (bool)
    """
    url = params.get("url")
    if not url:
        raise ValueError("Параметр 'url' обязателен для html_parser")

    timeout = params.get("timeout", config.timeout)
    proxy_url = params.get("proxy_url", config.proxy_url)
    user_agent = params.get("user_agent", config.user_agent)

    response = _extract_http(url, timeout=timeout, user_agent=user_agent, proxy_url=proxy_url)

    if response.get("error") or response.get("status_code", 0) != 200:
        raise ValueError(f"Ошибка загрузки страницы: {response.get('error', 'HTTP ' + str(response.get('status_code', 0)))}")

    content = response.get("content", "")
    parsed = _safe_html_parse(content)

    result = {
        "parser": "html_parser",
        "url": url,
        "status_code": response.get("status_code"),
        "content_type": response.get("content_type"),
        "encoding": response.get("encoding"),
        "content_length": response.get("content_length"),
    }

    if params.get("extract_title", True):
        result["title"] = parsed["title"]

    if params.get("extract_meta", True):
        result["meta_description"] = parsed["meta_description"]

    if params.get("extract_headings", True):
        result["headings"] = parsed["headings"]

    if params.get("extract_links", True):
        result["links"] = parsed["links"]

    if params.get("extract_images", True):
        result["images"] = parsed["images"]

    if params.get("extract_text", False):
        result["text_content"] = parsed["text_content"]
        result["word_count"] = parsed["word_count"]

    return result


# --- Built-in parser: data_extractor ---

async def parser_data_extractor(config: ParserConfig, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Извлечение структурированных данных из текста/HTML по шаблонам.

    params:
        - content: HTML или текст (обязательно)
        - patterns: словарь паттернов {имя: regex}
        - format: "json" или "csv"
    """
    content = params.get("content")
    if not content:
        raise ValueError("Параметр 'content' обязателен для data_extractor")

    patterns = params.get("patterns", {})
    fmt = params.get("format", "json")

    extracted = {}
    for name, pattern in patterns.items():
        matches = re.findall(pattern, content, re.IGNORECASE | re.MULTILINE)
        if matches:
            if isinstance(matches[0], tuple):
                extracted[name] = [dict(zip([f"{name}_{i}" for i in range(1, len(m)+1)], m)) for m in matches]
            else:
                extracted[name] = matches

    # Auto-detect common patterns if none specified
    if not patterns:
        # Email
        emails = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', content)
        if emails:
            extracted["emails"] = list(set(emails))

        # Phone numbers (Russian format)
        phones = re.findall(r'[\+]?[78][\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}', content)
        if phones:
            extracted["phones"] = list(set(phones))

        # URLs
        urls = re.findall(r'https?://[^\s<>"\']+', content)
        if urls:
            extracted["urls"] = list(set(urls))

        # Prices (Russian format)
        prices = re.findall(r'(\d[\d\s]*)\s*(?:руб|₽|USD|EUR|usd|eur)', content, re.IGNORECASE)
        if prices:
            extracted["prices"] = [p.replace(" ", "") for p in prices]

    return {
        "parser": "data_extractor",
        "extracted_fields": list(extracted.keys()),
        "total_matches": sum(len(v) if isinstance(v, list) else 0 for v in extracted.values()),
        "data": extracted,
    }


# --- Built-in parser: scheduled_crawler ---

async def parser_scheduled_crawler(config: ParserConfig, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Запланированный краулер: проверка изменений на страницах.

    params:
        - urls: список URL для мониторинга (обязательно)
        - check_interval: интервал проверки (сек, по умолчанию 3600)
        - save_hashes: сохранять хеши для отслеживания изменений (bool)
    """
    urls = params.get("urls", [])
    if not urls:
        raise ValueError("Параметр 'urls' обязателен для scheduled_crawler")

    check_interval = params.get("check_interval", 3600)
    save_hashes = params.get("save_hashes", True)
    timeout = params.get("timeout", config.timeout)
    proxy_url = params.get("proxy_url", config.proxy_url)
    user_agent = params.get("user_agent", config.user_agent)

    results = []
    changes_detected = 0

    for url in urls:
        response = _extract_http(url, timeout=timeout, user_agent=user_agent, proxy_url=proxy_url)

        page_info = {
            "url": url,
            "status_code": response.get("status_code", 0),
            "content_length": response.get("content_length", 0),
            "last_checked": datetime.utcnow().isoformat(),
        }

        if response.get("content"):
            content_hash = hashlib.sha256(response["content"].encode()).hexdigest()[:16]
            page_info["content_hash"] = content_hash

            # Check if hash file exists
            hash_file = Path("./parser_data/hashes") / f"{hashlib.md5(url.encode()).hexdigest()}.txt"
            if hash_file.exists():
                old_hash = hash_file.read_text().strip()
                if old_hash != content_hash:
                    page_info["changed"] = True
                    page_info["old_hash"] = old_hash
                    page_info["new_hash"] = content_hash
                    changes_detected += 1
                else:
                    page_info["changed"] = False
            else:
                page_info["changed"] = None  # First check
                page_info["first_seen"] = True

            if save_hashes:
                hash_file.parent.mkdir(parents=True, exist_ok=True)
                hash_file.write_text(content_hash)

        results.append(page_info)

    return {
        "parser": "scheduled_crawler",
        "urls_checked": len(results),
        "changes_detected": changes_detected,
        "check_interval_seconds": check_interval,
        "results": results,
    }


# --- Built-in parser: proxy_crawler ---

async def parser_proxy_crawler(config: ParserConfig, params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Краулер через прокси: обход с использованием прокси-сервера.

    params:
        - url: стартовый URL (обязательно)
        - proxy_url: URL прокси (обязательно)
        - max_pages: макс. страниц
        - rotate_proxies: ротация прокси (bool)
        - proxy_list: список прокси (если rotate_proxies=True)
    """
    url = params.get("url")
    proxy_url = params.get("proxy_url")

    if not url:
        raise ValueError("Параметр 'url' обязателен для proxy_crawler")
    if not proxy_url:
        raise ValueError("Параметр 'proxy_url' обязателен для proxy_crawler")

    max_pages = params.get("max_pages", config.max_pages)
    rotate_proxies = params.get("rotate_proxies", False)
    proxy_list = params.get("proxy_list", [proxy_url]) if rotate_proxies else [proxy_url]
    delay = params.get("delay", config.delay_between_requests)
    timeout = params.get("timeout", config.timeout)

    stats = CrawlStats(start_time=time.time())
    visited: set = set()
    queue: List[str] = [url]
    results: List[Dict[str, Any]] = []
    proxy_index = 0

    while queue and len(visited) < max_pages:
        current_url = queue.pop(0)
        if current_url in visited:
            continue
        visited.add(current_url)

        # Select proxy
        current_proxy = proxy_list[proxy_index % len(proxy_list)]
        if rotate_proxies:
            proxy_index += 1

        response = _extract_http(current_url, timeout=timeout,
                                 user_agent=config.user_agent, proxy_url=current_proxy)
        stats.bytes_downloaded += response.get("content_length", 0)

        if response.get("error") or response.get("status_code", 0) != 200:
            stats.pages_failed += 1
            continue

        stats.pages_visited += 1
        parsed = _safe_html_parse(response.get("content", ""))
        stats.links_found += len(parsed["links"])

        page_result = {
            "url": current_url,
            "title": parsed["title"],
            "proxy_used": current_proxy,
            "status": "success",
            "links_count": len(parsed["links"]),
            "word_count": parsed["word_count"],
        }

        # Add new links to queue
        for link in parsed["links"]:
            normalized = _normalize_url(current_url, link["href"])
            if normalized and _is_same_domain(current_url, normalized):
                if normalized not in visited and len(visited) < max_pages:
                    queue.append(normalized)

        results.append(page_result)
        stats.data_items += 1

        if delay > 0:
            await asyncio.sleep(delay)

    stats.end_time = time.time()

    return {
        "parser": "proxy_crawler",
        "start_url": url,
        "pages_crawled": len(results),
        "stats": {
            "pages_visited": stats.pages_visited,
            "pages_failed": stats.pages_failed,
            "links_found": stats.links_found,
            "data_items": stats.data_items,
            "bytes_downloaded": stats.bytes_downloaded,
            "elapsed_seconds": round(stats.elapsed, 2),
            "proxies_used": list(set(r["proxy_used"] for r in results)),
        },
        "results": results,
    }


# Registry of built-in parsers
BUILTIN_PARSERS: Dict[str, Callable] = {
    "web_crawler": parser_web_crawler,
    "html_parser": parser_html_parser,
    "data_extractor": parser_data_extractor,
    "scheduled_crawler": parser_scheduled_crawler,
    "proxy_crawler": parser_proxy_crawler,
}


# --------------------------------------------------------------------------- #
#  Parser Manager (business logic)
# --------------------------------------------------------------------------- #

class ParserManager:
    """Центральный менеджер парсеров и задач."""

    def __init__(self, storage: TaskStorage, config_storage: ParserConfigStorage):
        self.storage = storage
        self.config_storage = config_storage
        self._parsers: Dict[str, ParserConfig] = {}
        self._active_tasks: Dict[str, asyncio.Task] = {}
        self._running = False
        self._executor = ThreadPoolExecutor(max_workers=4)

        # Load parsers from config
        for config in config_storage.list_parsers():
            self._parsers[config.parser_id] = config

    def register_parser(self, config: ParserConfig) -> None:
        self._parsers[config.parser_id] = config
        self.config_storage.add_parser(config)

    def get_parser(self, parser_id: str) -> Optional[ParserConfig]:
        return self._parsers.get(parser_id)

    def list_parsers(self) -> List[ParserConfig]:
        return list(self._parsers.values())

    def remove_parser(self, parser_id: str) -> bool:
        if parser_id in self._parsers:
            del self._parsers[parser_id]
            return self.config_storage.remove_parser(parser_id)
        return False

    def get_builtin_parsers(self) -> List[str]:
        """Возвращает список встроенных парсеров."""
        return list(BUILTIN_PARSERS.keys())

    async def start_task(self, parser_id: str, params: Optional[Dict[str, Any]] = None) -> ParseTask:
        """Запуск задачи парсинга."""
        # Check if it's a built-in parser
        if parser_id in BUILTIN_PARSERS:
            config = ParserConfig(
                parser_id=parser_id,
                name=parser_id,
                description=f"Built-in parser: {parser_id}",
            )
        else:
            config = self._parsers.get(parser_id)
            if not config:
                raise ValueError(f"Parser '{parser_id}' not found. Use one of: {self.get_builtin_parsers()}")

        task = self.storage.get_or_create_task(parser_id, **params or {})
        task.status = TaskStatus.RUNNING
        task.started_at = datetime.utcnow()
        task.progress = 0.0

        async def run_parser():
            try:
                parser_func = BUILTIN_PARSERS.get(parser_id)
                if not parser_func:
                    raise ValueError(f"Parser '{parser_id}' not implemented")

                result = await parser_func(config, params or {})

                # Save result to file
                result_path = self.storage.storage_path.parent / "results" / f"{task.task_id}.json"
                result_path.parent.mkdir(parents=True, exist_ok=True)
                with open(result_path, "w", encoding="utf-8") as f:
                    json.dump(result, f, indent=2, ensure_ascii=False, default=str)

                task.status = TaskStatus.COMPLETED
                task.completed_at = datetime.utcnow()
                task.progress = 100.0
                task.result_path = str(result_path)
                task.result_data = result

            except Exception as e:
                task.status = TaskStatus.FAILED
                task.completed_at = datetime.utcnow()
                task.error_message = str(e)

            self.storage.update_task(task)

        async_task = asyncio.create_task(run_parser())
        self._active_tasks[task.task_id] = async_task
        return task

    async def cancel_task(self, task_id: str) -> bool:
        """Отмена задачи."""
        if task_id in self._active_tasks:
            task = self.storage.get_task(task_id)
            if task and task.status == TaskStatus.RUNNING:
                task.status = TaskStatus.CANCELLED
                task.completed_at = datetime.utcnow()
                self.storage.update_task(task)

            self._active_tasks[task_id].cancel()
            try:
                await self._active_tasks[task_id]
            except (asyncio.CancelledError, Exception):
                pass
            del self._active_tasks[task_id]
            return True
        return False

    async def start_scheduler(self) -> None:
        """Фоновый планировщик задач."""
        self._running = True
        last_run: Dict[str, Optional[datetime]] = {pid: None for pid in self._parsers.keys()}

        while self._running:
            now = datetime.utcnow()

            for parser_id, config in self._parsers.items():
                if not config.schedule or not self._running or not config.enabled:
                    continue

                try:
                    # Simple cron-like scheduling
                    if " " in config.schedule and config.schedule.count(" ") >= 4:
                        # Cron expression: "minute hour day month weekday"
                        parts = config.schedule.split()
                        if len(parts) == 5:
                            minute, hour, day, month, weekday = parts

                            # Check if we should run now
                            should_run = True

                            if minute != "*" and now.minute != int(minute):
                                should_run = False
                            if hour != "*" and now.hour != int(hour):
                                should_run = False
                            if day != "*" and now.day != int(day):
                                should_run = False
                            if month != "*" and now.month != int(month):
                                should_run = False
                            if weekday != "*" and now.weekday() != int(weekday):
                                should_run = False

                            if should_run:
                                last_key = f"{parser_id}:{now.strftime('%Y-%m-%d-%H')}"
                                if last_run.get(parser_id) != last_key:
                                    await self.start_task(parser_id)
                                    last_run[parser_id] = last_key
                    else:
                        # ISO date or interval
                        try:
                            target = datetime.fromisoformat(config.schedule.replace("Z", "+00:00").replace("+00:00", ""))
                            if now >= target and last_run.get(parser_id) is None:
                                await self.start_task(parser_id)
                                last_run[parser_id] = now
                        except (ValueError, TypeError):
                            pass

                except Exception:
                    pass

            await asyncio.sleep(60)

    async def stop_scheduler(self) -> None:
        self._running = False


# --------------------------------------------------------------------------- #
#  Plugin implementation
# --------------------------------------------------------------------------- #

class PluginImpl(Plugin):
    """Parser Manager plugin for Kerniq."""

    def __init__(self) -> None:
        self._manifest_obj: Optional[PluginManifest] = None
        self._context: Optional[PluginContext] = None
        self._storage: Optional[TaskStorage] = None
        self._config_storage: Optional[ParserConfigStorage] = None
        self._manager: Optional[ParserManager] = None
        self._scheduler_task: Optional[asyncio.Task] = None

    @property
    def manifest(self) -> PluginManifest:
        if not self._manifest_obj:
            self._manifest_obj = PluginManifest(
                plugin_id="parser_manager",
                name="Parser Manager",
                version="0.1.1",
                api_version="1.0",
                entry_point="main.PluginImpl",
                description="Tools for data parsing, crawling, and background tasks in Kerniq",
                capabilities=["tools"],
            )
        return self._manifest_obj

    def settings_schema(self):
        # No plugin-level settings; return an empty schema to satisfy validation
        from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType
        return SettingsSchema(
            component_id="parser_manager",
            component_type="plugin",
            title="Parser Manager",
            fields=[],
        )

    async def initialize(self, context: PluginContext) -> bool:
        """Инициализация плагина."""
        self._context = context

        # Create storage
        self._storage = TaskStorage("./parser_data/tasks")
        self._config_storage = ParserConfigStorage("./parser_data/parsers")
        self._manager = ParserManager(self._storage, self._config_storage)

        # Register built-in parsers as default configs
        for parser_id in BUILTIN_PARSERS:
            if not self._config_storage.get_parser(parser_id):
                self._manager.register_parser(ParserConfig(
                    parser_id=parser_id,
                    name=parser_id.replace("_", " ").title(),
                    description=f"Built-in {parser_id} parser",
                ))

        # Load tools
        import importlib.util
        _tools_path = os.path.join(os.path.dirname(__file__), "tools", "__init__.py")
        _tools_spec = importlib.util.spec_from_file_location("parser_manager_tools", _tools_path)
        _tools_mod = importlib.util.module_from_spec(_tools_spec)
        _tools_spec.loader.exec_module(_tools_mod)
        create_tools = _tools_mod.create_tools
        tools = create_tools(self)

        for tool in tools:
            context.register_tool(tool, expose_to_agent=True)

        # Start scheduler
        if self._manager:
            self._scheduler_task = asyncio.create_task(self._manager.start_scheduler())

        if self._context and self._context.logger:
            self._context.logger.info("Parser Manager v2.0 initialized with %d built-in parsers",
                                       len(BUILTIN_PARSERS))

        return True

    async def shutdown(self) -> None:
        """Graceful shutdown."""
        if self._manager:
            await self._manager.stop_scheduler()

        if self._scheduler_task:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass

        if self._context and self._context.logger:
            self._context.logger.info("Parser Manager shutdown complete")
