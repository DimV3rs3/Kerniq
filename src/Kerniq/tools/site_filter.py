"""Drop web addresses before they reach the model.

The check looks at http and https hosts only. A domain blocks that name and
its subdomains. An address that is not a web URL is left alone.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlparse

_HTTP = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)


@dataclass(frozen=True)
class SitePolicy:
    enabled: bool = False
    mode: str = "deny"  # deny | allow
    rules: tuple[str, ...] = ()

    def allows_url(self, url: str) -> bool:
        if not self.enabled:
            return True
        host = host_of(url)
        if not host:
            return True
        matched = any(host_matches(host, rule) for rule in self.rules)
        if self.mode == "allow":
            return matched
        return not matched


def host_of(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    try:
        parsed = urlparse(raw)
    except Exception:
        return ""
    if parsed.scheme not in {"http", "https"}:
        return ""
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or any(ch.isspace() for ch in host):
        return ""
    return _normalize_host(host)


def normalize_rule(line: str) -> str:
    text = (line or "").strip().lower()
    if not text or text.startswith("#"):
        return ""
    text = text.split()[0].strip(".,;")
    if "://" in text:
        return host_of(text)
    text = text.split("/")[0]
    if text.startswith("[") and "]" in text:
        text = text[1:text.index("]")]
    elif text.count(":") == 1 and not _is_ip(text):
        text = text.split(":", 1)[0]
    if text.startswith("*."):
        text = text[2:]
    return _normalize_host(text.strip("."))


def parse_rules(blob: str) -> tuple[str, ...]:
    found: list[str] = []
    for line in re.split(r"[\n,;]+", blob or ""):
        rule = normalize_rule(line)
        if rule and rule not in found:
            found.append(rule)
    return tuple(found)


def host_matches(host: str, rule: str) -> bool:
    left = _normalize_host(host)
    right = _normalize_host(rule)
    if not left or not right:
        return False
    if _is_ip(right) or _is_ip(left):
        return left == right
    return left == right or left.endswith("." + right)


def denied_reason(url: str, policy: SitePolicy | None = None) -> str:
    """Empty when the address may be shown. Otherwise a short refusal."""
    current = policy if policy is not None else load_site_policy()
    if current.allows_url(url):
        return ""
    host = host_of(url) or "that host"
    if current.mode == "allow":
        return f"Site filter: {host} is not on the allow list, so it was not given to the model."
    return f"Site filter: {host} is blocked, so it was not given to the model."


def redact_urls(text: str, policy: SitePolicy | None = None) -> str:
    current = policy if policy is not None else load_site_policy()
    if not current.enabled or not text:
        return text or ""

    def replace(match: re.Match) -> str:
        raw = match.group(0)
        trimmed = raw.rstrip(".,);")
        tail = raw[len(trimmed):]
        if current.allows_url(trimmed):
            return raw
        return "[blocked site]" + tail

    return _HTTP.sub(replace, text)


def scrub_output(content: str, output, policy: SitePolicy | None = None):
    """Remove a blocked page body. Redact leftover web addresses in the text."""
    current = policy if policy is not None else load_site_policy()
    if not current.enabled:
        return content, output
    if isinstance(output, dict):
        for key in ("url", "final_url"):
            page = output.get(key)
            if page and not current.allows_url(str(page)):
                note = denied_reason(str(page), current)
                kept = {
                    key: output.get(key)
                    for key in output
                    if key not in {"text", "images", "image", "snippet", "content"}
                }
                kept["blocked"] = True
                return note, kept
        rows = output.get("results")
        if isinstance(rows, list):
            output = dict(output)
            output["results"] = [
                row for row in rows
                if not (isinstance(row, dict) and row.get("url") and not current.allows_url(str(row.get("url"))))
            ]
    return redact_urls(content, current), output


def load_site_policy() -> SitePolicy:
    try:
        from Kerniq.devtools.paths import find_project_root
        from Kerniq.settings.ui_store import UiSettingsStore

        root = find_project_root()
        if root is None:
            return SitePolicy()
        agent = UiSettingsStore(root / "state").load().agent
    except Exception:
        return SitePolicy()
    mode = str(getattr(agent, "site_filter_mode", "deny") or "deny").lower()
    if mode not in {"deny", "allow"}:
        mode = "deny"
    return SitePolicy(
        enabled=bool(getattr(agent, "site_filter_enabled", False)),
        mode=mode,
        rules=parse_rules(str(getattr(agent, "site_filter_hosts", "") or "")),
    )


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _normalize_host(host: str) -> str:
    text = (host or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if _is_ip(text):
        return str(ipaddress.ip_address(text))
    try:
        return text.encode("idna").decode("ascii")
    except Exception:
        return text
