"""Web search tool using DuckDuckGo HTML (httpx only, no urllib)."""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from html import unescape
from html.parser import HTMLParser as _HTMLParser
from typing import Any, Dict, List, Optional

# Absolute ban on urllib – implement minimal query encoding ourselves.
from ....interfaces.tools import Tool, ToolResult
from ....interfaces.settings_schema import SettingsSchema, SettingField, SettingType

logger = logging.getLogger(__name__)


def _url_host(url: str) -> str:
    raw = (url or "").split("://", 1)[-1]
    raw = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in raw:
        raw = raw.rsplit("@", 1)[-1]
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end].strip().lower() if end > 1 else ""
    return raw.split(":")[0].strip().lower().rstrip(".")


def blocked_fetch_url(url: str) -> str:
    """Reject loopback, private, and link-local targets. Empty means allowed."""
    host = _url_host(url)
    if not host:
        return "URL has no host"
    if host in {"localhost", "metadata", "metadata.google.internal"} or host.endswith(".localhost"):
        return "Local and metadata URLs are denied"
    addresses = []
    try:
        addresses.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except Exception:
            return ""
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0]))
            except Exception:
                continue
    for ip in addresses:
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return "Local, private, and link-local URLs are denied"
    return ""


def denied_public_url(url: str) -> str:
    """Private targets and the site filter. Empty means the address may be read."""
    local = blocked_fetch_url(url)
    if local:
        return local
    from Kerniq.tools.site_filter import denied_reason

    return denied_reason(url)


_DROP_TAGS = {
    "script", "style", "noscript", "svg", "canvas", "iframe",
    "object", "embed", "template",
}
_BREAK_TAGS = {
    "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "header", "footer", "blockquote", "pre", "table", "hr",
}
_AD_TOKEN = re.compile(
    r"(?:^|[^a-z0-9])(?:"
    r"ads?|advert(?:isement|s)?|sponsored?|sponsorship|"
    r"ad[-_](?:slot|unit|box|wrap|wrapper|container|banner|block|sense|label|iframe)|"
    r"google[-_]?ads?|adsense|doubleclick|taboola|outbrain|"
    r"cookie[-_](?:banner|consent|notice|popup|bar)|"
    r"gdpr|consent[-_](?:banner|popup)|newsletter[-_](?:popup|modal)|"
    r"promo[-_](?:banner|bar)|social[-_]?share"
    r")(?:[^a-z0-9]|$)",
    re.I,
)
_SKIP_IMAGE = re.compile(
    r"pixel|tracker|spacer|1x1|favicon|sprite|emoji|badge|icon|avatar|logo|ads?|advert|doubleclick|adservice",
    re.I,
)
_RAW_CAP = 4_000_000
_PAGE_IMAGES = 3


def _attr_map(attrs) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for key, value in attrs or []:
        if key:
            out[str(key).lower()] = "" if value is None else str(value)
    return out


def _looks_like_ad(tag: str, attrs: Dict[str, str]) -> bool:
    if tag in {"ins"}:
        return True
    blob = " ".join([
        tag,
        attrs.get("id", ""),
        attrs.get("class", ""),
        attrs.get("role", ""),
        attrs.get("aria-label", ""),
        attrs.get("data-ad", ""),
        attrs.get("data-ad-client", ""),
        attrs.get("data-ad-slot", ""),
    ])
    if attrs.get("data-ad-client") or attrs.get("data-ad-slot") or "data-ad" in attrs:
        return True
    return _AD_TOKEN.search(blob) is not None


def _abs_url(base: str, src: str) -> str:
    raw = (src or "").strip().strip("\"'")
    if not raw or raw.startswith(("#", "data:", "javascript:", "blob:", "mailto:")):
        return ""
    if raw.startswith("//"):
        scheme = "https" if (base or "").startswith("https") else "http"
        return scheme + ":" + raw
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    if not base:
        return ""
    root = base.split("#", 1)[0].split("?", 1)[0]
    if raw.startswith("/"):
        host = root.split("://", 1)[-1].split("/", 1)[0]
        scheme = root.split("://", 1)[0] if "://" in root else "https"
        return scheme + "://" + host + raw
    folder = root.rsplit("/", 1)[0] if "/" in root.split("://", 1)[-1] else root
    return folder + "/" + raw.lstrip("./")


def _image_candidate(base: str, src: str, attrs: Dict[str, str] | None = None) -> str:
    url = _abs_url(base, src)
    if not url or _SKIP_IMAGE.search(url):
        return ""
    attrs = attrs or {}
    for key in ("width", "height"):
        raw = (attrs.get(key) or "").strip().rstrip("px")
        if raw.isdigit() and int(raw) <= 40:
            return ""
    return url


class PageText(_HTMLParser):
    """Drop scripts, styles, and (optionally) ad blocks. Keep readable text."""

    def __init__(self, *, strip_ads: bool, page_url: str):
        super().__init__(convert_charrefs=True)
        self.strip_ads = strip_ads
        self.page_url = page_url
        self.skip = 0
        self.ad = 0
        self._title = False
        self.title_parts: List[str] = []
        self.parts: List[str] = []
        self.images: List[str] = []

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, close=False)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, close=True)

    def _open(self, tag, attrs, close: bool):
        tag = (tag or "").lower()
        fields = _attr_map(attrs)
        if tag == "meta":
            prop = (fields.get("property") or fields.get("name") or "").lower()
            if prop in {"og:image", "twitter:image"}:
                url = _image_candidate(self.page_url, fields.get("content") or "")
                if url and url not in self.images:
                    self.images.insert(0, url)
            return
        if tag == "link":
            return
        if tag in _DROP_TAGS:
            if not close:
                self.skip += 1
            return
        if self.skip:
            return
        if tag == "img" or tag == "source":
            src = fields.get("src") or ""
            if not src and fields.get("srcset"):
                src = fields["srcset"].split(",")[0].strip().split(" ")[0]
            url = _image_candidate(self.page_url, src, fields)
            if url and url not in self.images:
                self.images.append(url)
            return
        if tag == "title":
            self._title = True
            return
        if self.strip_ads and (self.ad or _looks_like_ad(tag, fields)):
            if not close:
                self.ad += 1
            return
        if tag in _BREAK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag in _DROP_TAGS and self.skip:
            self.skip -= 1
            return
        if tag == "title":
            self._title = False
            return
        if self.ad and tag not in _DROP_TAGS:
            self.ad = max(0, self.ad - 1)
            if tag in _BREAK_TAGS:
                self.parts.append("\n")
            return
        if tag in _BREAK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.skip or self.ad or not data:
            return
        if self._title:
            self.title_parts.append(data)
            return
        self.parts.append(data)

    def handle_comment(self, data):
        return

    def result(self) -> str:
        title = re.sub(r"\s+", " ", "".join(self.title_parts)).strip()
        body = unescape("".join(self.parts)).replace("\xa0", " ")
        lines = []
        if title:
            lines.append(title)
        for line in body.splitlines():
            line = re.sub(r"[ \t]+", " ", line).strip()
            if line:
                lines.append(line)
        return "\n".join(lines)


def clean_html(html: str, *, strip_ads: bool, page_url: str = "") -> tuple[str, List[str]]:
    parser = PageText(strip_ads=strip_ads, page_url=page_url)
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:
        logger.exception("page clean failed")
    return parser.result(), parser.images


def clip_cleaned(text: str, limit: int) -> str:
    """Cut the cleaned text. The limit is characters of that text, not of the HTML."""
    cap = max(1, int(limit or 0))
    body = text or ""
    if len(body) <= cap:
        return body
    return body[:cap].rstrip() + "\n…[truncated]"


def raw_download_cap(text_limit: int) -> int:
    return min(_RAW_CAP, max(800_000, int(text_limit or 0) * 8))


def _url_encode(s: str) -> str:
    """Minimal URL query encoding without urllib."""
    out = []
    for ch in s:
        o = ord(ch)
        if (
            (48 <= o <= 57)
            or (65 <= o <= 90)
            or (97 <= o <= 122)
            or ch in "-_.~"
        ):
            out.append(ch)
        elif ch == " ":
            out.append("+")
        else:
            out.append(f"%{o:02X}")
    return "".join(out)


class WebSearchTool(Tool):
    _can_background = True

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_results: int = 5,
        timeout: float = 20.0,
        strip_ads: bool = True,
        user_agent: str = "Kerniq/0.1 (web_search)",
    ):
        self.enabled = enabled
        self.max_results = max_results
        self.timeout = timeout
        self.strip_ads = strip_ads
        self.user_agent = user_agent
        self.cfg_collapsible = True

    @property
    def category(self) -> str:
        return "web"

    @property
    def pack_id(self) -> str:
        return "web"

    @property
    def ui_icon(self) -> str:
        return "🔍"

    @property
    def collapsible(self) -> bool:
        return bool(getattr(self, "cfg_collapsible", True))

    @property
    def display_phrase(self) -> str:
        return "searches"

    def settings_schema(self):
        return SettingsSchema(
            component_id=self.tool_id,
            component_type="tool",
            title=self.name,
            fields=[
                SettingField(key="max_results", label="Default max results", type=SettingType.INT, default=5, minimum=1, maximum=20),
                SettingField(key="timeout", label="Timeout (sec)", type=SettingType.FLOAT, default=20.0, minimum=1, maximum=120),
                SettingField(
                    key="strip_ads",
                    label="Strip ads",
                    type=SettingType.BOOL,
                    default=True,
                    description="Drop sponsored results before the model sees them.",
                ),
            ],
        )

    def apply_settings(self, values):
        if not values:
            return
        if "max_results" in values:
            self.max_results = int(values["max_results"])
        if "timeout" in values:
            self.timeout = float(values["timeout"])
        if "strip_ads" in values:
            self.strip_ads = bool(values["strip_ads"])

    @property
    def tool_id(self) -> str:
        return "web_search"

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Search the web and return titles, URLs, and snippets. "
            "Call this before you answer any fact that is not already in the chat or in a file you just read. "
            "Then call fetch_url on the page you will rely on. A snippet is not the source. "
            "Sponsored results are omitted unless Strip ads is turned off."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {
                    "type": "integer",
                    "description": "Max results to return",
                    "default": 5,
                },
            },
            "required": ["query"],
        }

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = arguments.get("tool_call_id", "unknown")
        if not self.enabled:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Web search is disabled in tool settings.",
                error="DISABLED",
            )

        query = (arguments.get("query") or "").strip()
        if not query:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Empty search query",
                error="VALIDATION",
            )

        max_results = int(arguments.get("max_results") or self.max_results)
        max_results = max(1, min(max_results, 10))

        try:
            import httpx
        except ImportError:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="httpx is required for web search",
                error="DEPENDENCY",
            )

        url = f"https://html.duckduckgo.com/html/?q={_url_encode(query)}"
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=True
            ) as client:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                html = resp.text
        except Exception as e:
            logger.warning("Web search failed: %s", e)
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=f"Web search request failed: {e}",
                error="NETWORK",
            )

        results = self._parse_ddg_html(html, max_results)
        results = [row for row in results if not denied_public_url(row.get("url") or "")]
        if not results:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="success",
                output={"query": query, "results": []},
                human_readable=f"No results found for: {query}",
            )

        lines = [f"Search results for '{query}':", "Call fetch_url on the page you will use. A snippet is not the source."]
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r['title']}")
            lines.append(f"   URL: {r['url']}")
            if r.get("snippet"):
                lines.append(f"   {r['snippet']}")
        return ToolResult(
            tool_call_id=call_id,
            tool_id=self.tool_id,
            status="success",
            output={"query": query, "results": results},
            human_readable="\n".join(lines),
        )

    def _parse_ddg_html(self, html: str, limit: int) -> List[Dict[str, str]]:
        results: List[Dict[str, str]] = []
        # DuckDuckGo HTML result blocks
        pattern = re.compile(
            r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?'
            r'class="result__snippet"[^>]*>(.*?)</(?:a|td|div)',
            re.DOTALL | re.IGNORECASE,
        )
        for m in pattern.finditer(html):
            if self._sponsored(html, m.start()):
                continue
            href = unescape(m.group(1))
            title = re.sub(r"<[^>]+>", "", unescape(m.group(2))).strip()
            snippet = re.sub(r"<[^>]+>", "", unescape(m.group(3))).strip()
            # DDG sometimes wraps redirects
            if "uddg=" in href:
                # extract uddg= parameter value
                um = re.search(r"uddg=([^&]+)", href)
                if um:
                    href = self._pct_decode(um.group(1))
            if not title:
                continue
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= limit:
                break

        if results:
            return results

        # Fallback simpler pattern
        simple = re.compile(
            r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL | re.IGNORECASE,
        )
        for m in simple.finditer(html):
            if self._sponsored(html, m.start()):
                continue
            href = unescape(m.group(1))
            title = re.sub(r"<[^>]+>", "", unescape(m.group(2))).strip()
            if "uddg=" in href:
                um = re.search(r"uddg=([^&]+)", href)
                if um:
                    href = self._pct_decode(um.group(1))
            if title:
                results.append({"title": title, "url": href, "snippet": ""})
            if len(results) >= limit:
                break
        return results

    def _sponsored(self, html: str, start: int) -> bool:
        if not self.strip_ads:
            return False
        window = html[max(0, start - 400):start].lower()
        closer = max(window.rfind("</div>"), window.rfind("</li>"), window.rfind("</article>"))
        if closer >= 0:
            window = window[closer + 1:]
        return "result--ad" in window or "badge--ad" in window or "result__badge" in window

    @staticmethod
    def _pct_decode(s: str) -> str:
        """Percent-decode without urllib."""
        out = []
        i = 0
        while i < len(s):
            if s[i] == "%" and i + 2 < len(s):
                try:
                    out.append(chr(int(s[i + 1 : i + 3], 16)))
                    i += 3
                    continue
                except ValueError:
                    pass
            elif s[i] == "+":
                out.append(" ")
                i += 1
                continue
            out.append(s[i])
            i += 1
        return "".join(out)


class FetchUrlTool(Tool):
    _can_background = True

    def __init__(self, *, enabled: bool = True, timeout: float = 20.0, max_bytes: int = 100_000, strip_ads: bool = True):
        self.enabled = enabled
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.strip_ads = strip_ads
        self.cfg_collapsible = True

    @property
    def category(self) -> str:
        return "web"

    @property
    def pack_id(self) -> str:
        return "web"

    @property
    def ui_icon(self) -> str:
        return "🔗"

    @property
    def collapsible(self) -> bool:
        return bool(getattr(self, "cfg_collapsible", True))

    @property
    def display_phrase(self) -> str:
        return "fetches"

    def settings_schema(self):
        return SettingsSchema(
            component_id=self.tool_id,
            component_type="tool",
            title=self.name,
            fields=[
                SettingField(key="timeout", label="Timeout (sec)", type=SettingType.FLOAT, default=20.0, minimum=1, maximum=120),
                SettingField(
                    key="max_bytes",
                    label="Max cleaned characters",
                    type=SettingType.INT,
                    default=100_000,
                    minimum=1000,
                    maximum=2_000_000,
                    description="Counted on the cleaned page text, after HTML and ads are removed. Not on the raw HTML.",
                ),
                SettingField(
                    key="strip_ads",
                    label="Strip ads",
                    type=SettingType.BOOL,
                    default=True,
                    description="Remove advertisement, sponsor, and cookie-banner blocks before the model sees the page. Turn off to keep them.",
                ),
            ],
        )

    def apply_settings(self, values):
        if not values:
            return
        if "timeout" in values:
            self.timeout = float(values["timeout"])
        if "max_bytes" in values:
            self.max_bytes = int(values["max_bytes"])
        if "strip_ads" in values:
            self.strip_ads = bool(values["strip_ads"])

    @property
    def tool_id(self) -> str:
        return "fetch_url"

    @property
    def name(self) -> str:
        return "fetch_url"

    @property
    def risk_level(self) -> str:
        return "low"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Fetch a public http(s) page and return cleaned text, not HTML. "
            "Scripts, styles, and page metadata are removed. "
            "Advertisement blocks are removed unless Strip ads is off. "
            "The character limit applies to that cleaned text. "
            "If you can see images, pictures from the page are attached with the result."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "max_bytes": {
                    "type": "integer",
                    "description": "Max characters of cleaned text, not of the HTML.",
                    "default": 100000,
                },
            },
            "required": ["url"],
        }

    def _wants_images(self, context: Any) -> bool:
        meta = getattr(context, "metadata", None)
        if isinstance(meta, dict):
            return bool(meta.get("vision"))
        if isinstance(context, dict):
            return bool(context.get("vision"))
        return False

    async def _save_images(self, client, page_url: str, urls: List[str]) -> List[Dict[str, str]]:
        import tempfile
        from pathlib import Path

        from Kerniq.models.vision import image_record, sniff_image

        folder = Path(tempfile.gettempdir()) / "kerniq-page-images"
        folder.mkdir(parents=True, exist_ok=True)
        records: List[Dict[str, str]] = []
        for src in urls:
            if len(records) >= _PAGE_IMAGES:
                break
            if denied_public_url(src):
                continue
            try:
                resp = await client.get(src, headers={"User-Agent": "Kerniq/0.1 (fetch_url)"})
                resp.raise_for_status()
                raw = resp.content
            except Exception:
                continue
            if len(raw) < 800 or len(raw) > 1_500_000:
                continue
            mime = sniff_image(raw[:32])
            if not mime:
                continue
            suffix = {
                "image/png": ".png",
                "image/jpeg": ".jpg",
                "image/gif": ".gif",
                "image/webp": ".webp",
                "image/bmp": ".bmp",
            }.get(mime, ".img")
            dest = folder / f"page-{len(list(folder.glob('page-*'))) + 1}{suffix}"
            index = 1
            while dest.exists():
                dest = folder / f"page-{index}{suffix}"
                index += 1
            try:
                dest.write_bytes(raw)
            except OSError:
                continue
            record = image_record(dest, folder)
            if record:
                records.append(record)
        return records

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = arguments.get("tool_call_id", "unknown")
        if not self.enabled:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="fetch_url is disabled in tool settings.",
                error="DISABLED",
            )
        url = (arguments.get("url") or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Only http(s) URLs are allowed",
                error="VALIDATION",
            )
        blocked = denied_public_url(url)
        if blocked:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=blocked,
                error="VALIDATION",
            )
        text_limit = int(arguments.get("max_bytes") or self.max_bytes or 100_000)
        try:
            import httpx

            async def _reject_private(request):
                reason = denied_public_url(str(request.url))
                if reason:
                    raise PermissionError(reason)

            raw_cap = raw_download_cap(text_limit)
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                event_hooks={"request": [_reject_private]},
            ) as client:
                chunks = []
                total = 0
                async with client.stream(
                    "GET",
                    url,
                    headers={"User-Agent": "Kerniq/0.1 (fetch_url)", "Accept": "text/html,application/xhtml+xml,text/plain,*/*"},
                ) as resp:
                    resp.raise_for_status()
                    status = resp.status_code
                    final_url = str(resp.url)
                    ctype = (resp.headers.get("content-type") or "").lower()
                    encoding = resp.encoding or "utf-8"
                    async for chunk in resp.aiter_bytes():
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= raw_cap:
                            break
                raw = b"".join(chunks)[:raw_cap]
                page = raw.decode(encoding, errors="replace")
                looks_html = "html" in ctype or "xml" in ctype or "<html" in page[:2000].lower() or "<body" in page[:4000].lower() or "<p" in page[:4000].lower() or "<script" in page[:4000].lower()
                images: List[Dict[str, str]] = []
                if looks_html:
                    text, image_urls = clean_html(page, strip_ads=bool(self.strip_ads), page_url=final_url)
                    if self._wants_images(context) and image_urls:
                        images = await self._save_images(client, final_url, image_urls)
                else:
                    text = re.sub(r"\s+\n", "\n", page).strip()
                text = clip_cleaned(text, text_limit)
                note = f"Fetched {final_url} ({status}). Cleaned text, {len(text)} characters."
                if self.strip_ads and looks_html:
                    note += " Ads removed."
                if images:
                    note += f" {len(images)} image(s) attached for you to look at."
                output = {"url": final_url, "status": status, "text": text, "chars": len(text)}
                if images:
                    output["images"] = images
                return ToolResult(
                    tool_call_id=call_id,
                    tool_id=self.tool_id,
                    status="success",
                    output=output,
                    human_readable=note + "\n\n" + text,
                )
        except Exception as e:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=f"Failed to fetch {url}: {e}",
                error="NETWORK",
            )


def _safe_download_name(url: str, header: str = "") -> str:
    raw = ""
    if "filename=" in (header or "").lower():
        part = header.split("filename=", 1)[-1].strip().strip("\"'")
        raw = part.split(";")[0].strip()
    if not raw:
        path = (url or "").split("?", 1)[0].split("#", 1)[0]
        if "://" in path:
            path = path.split("://", 1)[1]
            path = path.split("/", 1)[1] if "/" in path else ""
        raw = path.rstrip("/").rsplit("/", 1)[-1] if path else ""
    cleaned = []
    for ch in raw:
        if ch.isalnum() or ch in "._-":
            cleaned.append(ch)
        else:
            cleaned.append("_")
    name = "".join(cleaned).strip("._")[:120]
    return name or "download.bin"


def downloads_dir(workspace):
    """Physical downloads folder. The model sees it as ./downloads."""
    from pathlib import Path

    from Kerniq.server.homes import downloads_folder, jail_root

    jail = jail_root()
    if jail is not None:
        dest = downloads_folder(Path(jail))
    else:
        from Kerniq.security.roots import desktop_roots

        dest = desktop_roots(workspace).downloads
    dest.mkdir(parents=True, exist_ok=True)
    return dest


class DownloadFileTool(Tool):
    _can_background = True
    """Save a public file into .downloads. fetch_url only returns page text."""

    def __init__(self, workspace: str = ".", *, enabled: bool = True, timeout: float = 60.0, max_bytes: int = 50_000_000):
        self.workspace = workspace
        self.enabled = enabled
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.cfg_collapsible = True

    @property
    def category(self) -> str:
        return "web"

    @property
    def pack_id(self) -> str:
        return "web"

    @property
    def ui_icon(self) -> str:
        return "⬇"

    @property
    def collapsible(self) -> bool:
        return bool(getattr(self, "cfg_collapsible", True))

    @property
    def display_phrase(self) -> str:
        return "downloads"

    @property
    def tool_id(self) -> str:
        return "download_file"

    @property
    def name(self) -> str:
        return "download_file"

    @property
    def risk_level(self) -> str:
        return "critical"

    def plan_membership_default(self) -> bool:
        return False

    @property
    def description(self) -> str:
        return (
            "Download a public http(s) file into .downloads and return that relative path. "
            "Use this for a single public file. To clone a Git repository, use git_clone. "
            "Do not download a repository archive when git_clone can clone it. "
            "Local, private, and link-local URLs are denied."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "filename": {"type": "string", "description": "Optional file name inside .downloads"},
            },
            "required": ["url"],
        }

    def settings_schema(self):
        return SettingsSchema(
            component_id=self.tool_id,
            component_type="tool",
            title=self.name,
            fields=[
                SettingField(key="timeout", label="Timeout (sec)", type=SettingType.FLOAT, default=60.0, minimum=1, maximum=600),
                SettingField(key="max_bytes", label="Max download bytes", type=SettingType.INT, default=50_000_000, minimum=1000, maximum=500_000_000),
            ],
        )

    def apply_settings(self, values):
        if not values:
            return
        if "timeout" in values:
            self.timeout = float(values["timeout"])
        if "max_bytes" in values:
            self.max_bytes = int(values["max_bytes"])

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        call_id = arguments.get("tool_call_id", "unknown")
        if not self.enabled:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="download_file is disabled in tool settings.",
                error="DISABLED",
            )
        url = (arguments.get("url") or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable="Only http(s) URLs are allowed",
                error="VALIDATION",
            )
        blocked = denied_public_url(url)
        if blocked:
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=blocked,
                error="VALIDATION",
            )
        dest = None
        try:
            import httpx

            async def _reject_private(request):
                reason = denied_public_url(str(request.url))
                if reason:
                    raise PermissionError(reason)

            folder = downloads_dir(self.workspace)
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                event_hooks={"request": [_reject_private]},
            ) as client:
                async with client.stream(
                    "GET",
                    url,
                    headers={"User-Agent": "Kerniq/0.1.10 (download_file)"},
                ) as resp:
                    resp.raise_for_status()
                    header = resp.headers.get("content-disposition") or ""
                    if arguments.get("filename"):
                        name = _safe_download_name(str(arguments.get("filename") or ""))
                    else:
                        name = _safe_download_name(str(resp.url), header)
                    dest = folder / name
                    stem, suffix = dest.stem, dest.suffix
                    index = 1
                    while dest.exists():
                        dest = folder / f"{stem}_{index}{suffix}"
                        index += 1
                    total = 0
                    limit = int(self.max_bytes or 50_000_000)
                    with dest.open("wb") as handle:
                        async for chunk in resp.aiter_bytes():
                            total += len(chunk)
                            if total > limit:
                                raise ValueError(f"File is larger than {limit} bytes")
                            handle.write(chunk)
            shown = ".downloads/" + dest.name
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="success",
                output={"path": shown, "bytes": total, "url": url},
                human_readable=f"Saved {shown} ({total} bytes).",
            )
        except Exception as exc:
            try:
                if dest is not None and dest.is_file():
                    dest.unlink()
            except Exception:
                pass
            return ToolResult(
                tool_call_id=call_id,
                tool_id=self.tool_id,
                status="error",
                output=None,
                human_readable=f"Could not download {url}: {exc}",
                error="NETWORK",
            )
