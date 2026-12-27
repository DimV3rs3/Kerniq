"""Analysis cache for the reverse engineering toolkit.

Stores analysis results keyed by SHA-256 hash to avoid repeated
expensive analysis operations. Uses simple JSON files in the workspace
state directory.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


@dataclass
class CacheEntry:
    """A single cached analysis result."""
    sha256: str
    path: str
    format_type: str
    architecture: str
    bitness: int
    timestamp: float
    metadata: Dict[str, Any] = field(default_factory=dict)
    sections_data: List[Dict[str, Any]] = field(default_factory=list)
    imports_data: List[Dict[str, Any]] = field(default_factory=list)
    exports_data: List[Dict[str, Any]] = field(default_factory=list)
    strings_summary: str = ""
    disassembly_regions: List[Dict[str, Any]] = field(default_factory=list)
    functions_data: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> CacheEntry:
        return CacheEntry(**{k: v for k, v in data.items() if k in CacheEntry.__dataclass_fields__})


@dataclass
class CacheMetadata:
    """Metadata about the cache file itself."""
    version: int = 1
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    entries_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class AnalysisCache:
    """JSON-based analysis cache for binary reverse engineering results."""

    CACHE_FILE = "reveng_cache.json"
    CURRENT_VERSION = 1

    def __init__(self, state_dir: Optional[Path] = None):
        if state_dir is None:
            # Default to workspace .kerniq-view/state directory
            state_dir = Path(".kerniq-view") / "state"

        self._cache_path = state_dir / self.CACHE_FILE
        self._entries: Dict[str, CacheEntry] = {}
        self._metadata = CacheMetadata()
        self._loaded = False

    def ensure_loaded(self):
        """Load cache from disk if not already loaded."""
        if not self._loaded:
            self._load()
            self._loaded = True

    def _load(self):
        """Load cache entries from JSON file."""
        try:
            if not self._cache_path.exists():
                logger.debug("Cache file does not exist, starting fresh")
                return

            with open(self._cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Load metadata
            meta_data = data.get("_metadata", {})
            if isinstance(meta_data, dict):
                self._metadata = CacheMetadata(
                    version=meta_data.get("version", 1),
                    created_at=meta_data.get("created_at", time.time()),
                    updated_at=meta_data.get("updated_at", time.time()),
                )

            # Load entries (excluding metadata key)
            raw_entries = data.get("entries", {})
            if isinstance(raw_entries, dict):
                for sha256, entry_data in raw_entries.items():
                    if isinstance(entry_data, dict):
                        self._entries[sha256] = CacheEntry.from_dict(entry_data)

            self._metadata.entries_count = len(self._entries)
            logger.info("Loaded %d cache entries from %s", len(self._entries), self._cache_path)

        except (json.JSONDecodeError, OSError, TypeError) as e:
            logger.warning("Failed to load analysis cache: %s. Starting fresh.", e)
            self._entries = {}

    def _save(self):
        """Save cache entries to JSON file."""
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)

            data = {
                "_metadata": self._metadata.to_dict(),
                "version": self.CURRENT_VERSION,
                "entries": {sha: entry.to_dict() for sha, entry in self._entries.items()},
            }

            with open(self._cache_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, default=str)

            logger.debug("Saved %d cache entries to %s", len(self._entries), self._cache_path)

        except OSError as e:
            logger.error("Failed to save analysis cache: %s", e)

    def _sync_metadata(self):
        """Update metadata counts and timestamps."""
        self._metadata.entries_count = len(self._entries)
        self._metadata.updated_at = time.time()

    # ── Public API ────────────────────────────────────────────────────

    def get_entry(self, sha256: str) -> Optional[CacheEntry]:
        """Retrieve a cached analysis entry by SHA-256 hash."""
        self.ensure_loaded()
        return self._entries.get(sha256)

    def set_entry(self, sha256: str, path: str, metadata: Dict[str, Any]) -> None:
        """Store or update an analysis cache entry.

        Args:
            sha256: SHA-256 hash of the binary file.
            path: Original file path.
            metadata: Analysis results to cache (format, architecture, sections, imports, exports, etc.).
        """
        self.ensure_loaded()

        # Extract known fields from metadata
        entry = CacheEntry(
            sha256=sha256,
            path=path,
            format_type=str(metadata.get("format", "unknown")),
            architecture=str(metadata.get("architecture", "unknown")),
            bitness=int(metadata.get("bitness", 0)),
            timestamp=time.time(),
            metadata={k: v for k, v in metadata.items() if k not in ("sections", "imports", "exports")},
            sections_data=metadata.get("sections", []),
            imports_data=metadata.get("imports", []),
            exports_data=metadata.get("exports", []),
        )

        self._entries[sha256] = entry
        self._sync_metadata()

    def update_entry(self, sha256: str, updates: Dict[str, Any]) -> bool:
        """Update specific fields of an existing cache entry.

        Args:
            sha256: SHA-256 hash of the cached file.
            updates: Fields to update (e.g., {"strings_summary": "...", "functions_data": [...]}).

        Returns:
            True if entry existed and was updated, False otherwise.
        """
        self.ensure_loaded()

        if sha256 not in self._entries:
            return False

        entry = self._entries[sha256]
        for key, value in updates.items():
            setattr(entry, key, value)

        entry.timestamp = time.time()
        self._sync_metadata()
        return True

    def has_entry(self, sha256: str) -> bool:
        """Check if a cache entry exists for the given SHA-256."""
        self.ensure_loaded()
        return sha256 in self._entries

    def remove_entry(self, sha256: str) -> bool:
        """Remove a cache entry. Returns True if it existed."""
        self.ensure_loaded()
        result = sha256 in self._entries
        if result:
            del self._entries[sha256]
            self._sync_metadata()
        return result

    def clear(self) -> None:
        """Remove all cached entries and save."""
        self.ensure_loaded()
        self._entries.clear()
        self._sync_metadata()
        self._save()

    def get_cached_sections(self, sha256: str) -> List[Dict[str, Any]]:
        """Get cached section information for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.sections_data if entry else []

    def get_cached_imports(self, sha256: str) -> List[Dict[str, Any]]:
        """Get cached import information for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.imports_data if entry else []

    def get_cached_exports(self, sha256: str) -> List[Dict[str, Any]]:
        """Get cached export information for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.exports_data if entry else []

    def get_cached_strings(self, sha256: str) -> str:
        """Get cached strings summary for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.strings_summary if entry else ""

    def get_cached_functions(self, sha256: str) -> List[Dict[str, Any]]:
        """Get cached function information for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.functions_data if entry else []

    def get_cached_disassembly(self, sha256: str) -> List[Dict[str, Any]]:
        """Get cached disassembly regions for a file by SHA-256."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        return entry.disassembly_regions if entry else []

    def is_valid(self, sha256: str, max_age_hours: float = 72.0) -> bool:
        """Check if a cache entry exists and is not too old."""
        self.ensure_loaded()
        entry = self._entries.get(sha256)
        if not entry:
            return False

        age_seconds = time.time() - entry.timestamp
        max_age_seconds = max_age_hours * 3600
        return age_seconds < max_age_seconds

    def save(self) -> None:
        """Explicitly persist cache to disk."""
        self.ensure_loaded()
        self._sync_metadata()
        self._save()

    @property
    def entry_count(self) -> int:
        """Number of entries in the cache."""
        self.ensure_loaded()
        return len(self._entries)


# ── Cache helpers for tool integration ────────────────────────────────

def get_cache_path(state_dir: Optional[Path] = None) -> Path:
    """Get the path to the analysis cache file.

    Args:
        state_dir: State directory (default: .kerniq-view/state).

    Returns:
        Path to reveng_cache.json.
    """
    if state_dir is None:
        return Path(".kerniq-view") / "state" / AnalysisCache.CACHE_FILE
    return state_dir / AnalysisCache.CACHE_FILE


def initialize_cache() -> AnalysisCache:
    """Create and load a fresh analysis cache instance."""
    return AnalysisCache(Path(".kerniq-view") / "state")
