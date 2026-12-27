"""File delivery system for Telegram Integration plugin.

Handles:
- Detection of relevant output files produced during task execution
- Safe ZIP archive creation with path validation
- Size limit enforcement based on active Telegram API implementation
- Delivery to Telegram user
- Cleanup of temporary archives
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("plugin.telegram_integration.delivery")


# --------------------------------------------------------------------------- #
#  Constants                                                                  #
# --------------------------------------------------------------------------- #

_MAX_FILES_PER_ARCHIVE = 10
_DEFAULT_SIZE_LIMIT = 50 * 1024 * 1024  # 50 MB for cloud API
_LARGE_FILE_LIMIT = 2_000_000_000  # ~2 GB for local Bot API Server

# Files/directories to always exclude from archives
_EXCLUDE_EXTENSIONS = {
    ".pyc", ".pyo", ".class", ".o", ".so", ".dll", ".exe",
    ".log", ".tmp", ".temp", ".swp", ".swo",
}

_EXCLUDE_DIRS = {
    "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache",
    "venv", ".venv", "dist", "build", ".kerniq-venv",
    ".git", ".svn", "CVS",
}

_SENSITIVE_PATTERNS = {
    ".env", ".gitignore", "secrets.json", "credentials.json",
    "api_keys.txt", ".kerniq-secrets", "token.pem",
}


# --------------------------------------------------------------------------- #
#  File relevance detection                                                   #
# --------------------------------------------------------------------------- #

class RelevanceDetector:
    """Determines which files are relevant for delivery."""

    def __init__(self, workspace_root: Path):
        self._workspace = workspace_root.resolve()

    def is_within_workspace(self, file_path: Path) -> bool:
        """Check if a file is within the workspace directory."""
        try:
            return file_path.is_relative_to(self._workspace)
        except (OSError, ValueError):
            return False

    def is_sensitive_file(self, rel_path: str) -> bool:
        """Check if a file should be excluded for security reasons."""
        path = Path(rel_path)
        
        # Check filename patterns
        name_lower = path.name.lower()
        if name_lower in _SENSITIVE_PATTERNS:
            return True
        
        # Check extension
        suffix = path.suffix.lower()
        if suffix in _EXCLUDE_EXTENSIONS:
            return True
        
        # Check directory components for sensitive paths
        for part in path.parts:
            if part.startswith(".") and part not in (".", ".."):
                if any(s in part.lower() for s in ["secret", "key", "token", "password"]):
                    return True
                # Skip hidden system directories except .kerniq-view
                if part not in {".kerniq-view"}:
                    continue
        
        # Check directory exclusions
        parts = [p.lower() for p in path.parts]
        for excluded_dir in _EXCLUDE_DIRS:
            if excluded_dir in parts:
                return True
        
        return False

    def is_large_file(self, file_path: Path, limit_bytes: int) -> bool:
        """Check if a file exceeds the size limit."""
        try:
            return file_path.stat().st_size > limit_bytes
        except OSError:
            return True

    def get_relevant_files_from_events(
        self,
        events: List[Dict[str, Any]],
        max_count: int = _MAX_FILES_PER_ARCHIVE,
    ) -> List[Tuple[Path, str]]:
        """Extract relevant files from execution events.
        
        Args:
            events: Kerniq execution events (file_op, etc.)
            max_count: Maximum number of files to include
            
        Returns:
            List of (absolute_path, archive_relative_name) tuples
        """
        relevant_files = []
        seen_paths = set()
        
        for event in events:
            if not isinstance(event, dict):
                continue
            
            # Look for file operations
            op_type = event.get("type") or ""
            
            if op_type == "file_op":
                path = event.get("path", "")
                
                # Normalize path
                rel_path = str(path).replace("\\", "/").lstrip("./")
                
                if not rel_path:
                    continue
                
                full_path = self._workspace / rel_path
                
                # Validate path
                try:
                    resolved = full_path.resolve()
                    if not resolved.is_relative_to(self._workspace):
                        logger.warning("File outside workspace excluded: %s", rel_path)
                        continue
                except (OSError, ValueError):
                    continue
                
                # Skip sensitive files
                if self.is_sensitive_file(rel_path):
                    continue
                
                # Skip duplicates
                resolved_str = str(resolved)
                if resolved_str in seen_paths:
                    continue
                
                # Check file exists and is not empty
                try:
                    if not resolved.exists() or not resolved.is_file():
                        continue
                    
                    size = resolved.stat().st_size
                    if size == 0:
                        continue
                        
                except OSError:
                    continue
                
                seen_paths.add(resolved_str)
                
                arcname = str(resolved.relative_to(self._workspace))
                relevant_files.append((resolved, arcname))
                
                if len(relevant_files) >= max_count:
                    break
        
        return relevant_files

    def get_requested_files(
        self, requested_paths: List[str], limit_bytes: int
    ) -> List[Tuple[Path, str]]:
        """Get files explicitly requested by the user.
        
        Args:
            requested_paths: Paths the user asked to be included
            limit_bytes: Maximum file size
            
        Returns:
            List of (absolute_path, archive_relative_name) tuples
        """
        valid_files = []
        
        for rel_path in requested_paths:
            path = str(rel_path).replace("\\", "/").lstrip("./")
            
            if not path or ".." in path.split("/"):
                continue
            
            full_path = self._workspace / path
            
            # Validate
            try:
                resolved = full_path.resolve()
                if not resolved.is_relative_to(self._workspace):
                    logger.warning("Requested file outside workspace: %s", rel_path)
                    continue
                
                if not resolved.exists():
                    logger.info("Requested file does not exist: %s", rel_path)
                    continue
                    
            except (OSError, ValueError):
                continue
            
            # Check size limit
            try:
                if self.is_large_file(resolved, limit_bytes):
                    logger.warning("Requested file too large: %s (%d bytes)", rel_path, resolved.stat().st_size)
                    continue
            except OSError:
                continue
            
            arcname = str(resolved.relative_to(self._workspace))
            valid_files.append((resolved, arcname))
        
        return valid_files[:_MAX_FILES_PER_ARCHIVE]


# --------------------------------------------------------------------------- #
#  Archive creation                                                           #
# --------------------------------------------------------------------------- _

class ArchiveCreator:
    """Creates ZIP archives for Telegram delivery."""

    def __init__(self, output_dir: Path):
        self._output_dir = output_dir
        self._created_archives: List[Path] = []
        self._cleanup_interval: int = 3600  # 1 hour

    def create_archive(
        self,
        files: List[Tuple[Path, str]],
        description: str = "Telegram output",
    ) -> Optional[Path]:
        """Create a ZIP archive from the given files.
        
        Args:
            files: List of (source_path, arcname) tuples
            description: Description for the archive
            
        Returns:
            Path to created archive, or None on failure
        """
        if not files:
            return None
        
        import zipfile
        
        archive_name = f"telegram_output_{uuid.uuid4().hex[:8]}.zip"
        archive_path = self._output_dir / archive_name
        
        try:
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for source_path, arcname in files:
                    # Double-check path safety
                    if not self.is_safe_arcname(arcname):
                        logger.warning("Skipping unsafe archive name: %s", arcname)
                        continue
                    
                    try:
                        zf.write(source_path, arcname)
                    except (OSError, zipfile.BadZipFile) as exc:
                        logger.warning("Failed to add file to archive: %s - %s", source_path, exc)
            
            # Verify the archive was created and is not empty
            if archive_path.exists() and archive_path.stat().st_size > 0:
                self._created_archives.append(archive_path)
                logger.info("Created archive with %d files: %s (%d bytes)", 
                           len(files), archive_name, archive_path.stat().st_size)
                return archive_path
            
            logger.warning("Archive creation produced empty file")
            try:
                if archive_path.exists():
                    archive_path.unlink()
            except OSError:
                pass
            
            return None
            
        except Exception as exc:
            logger.error("Failed to create ZIP archive: %s", exc)
            try:
                if archive_path.exists():
                    archive_path.unlink()
            except OSError:
                pass
            return None

    @staticmethod
    def is_safe_arcname(arcname: str) -> bool:
        """Check if an archive path name is safe."""
        # Prevent path traversal
        if ".." in arcname.split("/"):
            return False
        
        # Must not start with /
        if arcname.startswith("/") or arcname.startswith("\\"):
            return False
        
        return True

    async def cleanup_old_archives(self) -> int:
        """Remove temporary archives older than the cleanup interval.
        
        Returns:
            Number of files cleaned up
        """
        now = time.monotonic()
        cleaned = 0
        
        for archive_path in list(self._created_archives):
            try:
                if not archive_path.exists():
                    self._created_archives.remove(archive_path)
                    continue
                
                age = now - archive_path.stat().st_mtime
                
                if age > self._cleanup_interval:
                    archive_path.unlink()
                    self._created_archives.remove(archive_path)
                    cleaned += 1
                    
            except OSError as exc:
                logger.warning("Failed to clean up archive %s: %s", archive_path, exc)
        
        return cleaned


# --------------------------------------------------------------------------- #
#  File delivery service                                                      #
# --------------------------------------------------------------------------- _

class FileDeliveryService:
    """Manages file delivery from Kerniq tasks to Telegram users."""

    def __init__(
        self,
        workspace_root: Path,
        attachments_dir: Path,
        max_file_size: int = _DEFAULT_SIZE_LIMIT,
        api_url: str = "https://api.telegram.org",
    ):
        self._detector = RelevanceDetector(workspace_root)
        self._creator = ArchiveCreator(attachments_dir)
        self._max_file_size = max_file_size
        
        # Detect API type from URL
        if "localhost" in api_url or "127.0.0.1" in api_url:
            self._is_local_api = True
            logger.info("Using local Bot API Server (larger file limits)")
        else:
            self._is_local_api = False
        
        # Delivery state per run
        self._delivery_state: Dict[str, Dict[str, Any]] = {}

    def detect_relevant_files(
        self, events: List[Dict], requested_files: Optional[List[str]] = None
    ) -> Tuple[List[Tuple[Path, str]], bool]:
        """Detect files relevant for delivery.
        
        Args:
            events: Execution events from the task
            requested_files: Files explicitly requested by user
            
        Returns:
            (files_to_include, has_sensitive_excluded) tuple
        """
        all_files = []
        has_exclusions = False
        
        # Get files from events
        event_files = self._detector.get_relevant_files_from_events(events)
        all_files.extend(event_files)
        
        if requested_files:
            requested = self._detector.get_requested_files(requested_files, self._max_file_size)
            
            for src_path, arcname in requested:
                # Check if already included from events
                existing_paths = {str(p[0]) for p in all_files}
                if str(src_path) not in existing_paths:
                    all_files.append((src_path, arcname))
        
        # Filter by size limit
        valid_files = []
        for src_path, arcname in all_files:
            try:
                if self._detector.is_large_file(src_path, self._max_file_size):
                    has_exclusions = True
                    continue
            except OSError:
                continue
            
            valid_files.append((src_path, arcname))
        
        return valid_files, has_exclusions

    async def create_and_prepare(
        self,
        run_id: str,
        events: List[Dict],
        requested_files: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Create archive and prepare for delivery.
        
        Returns a dict with delivery metadata:
        - archive_path: Path to ZIP file (or None)
        - file_count: Number of files included
        - size_bytes: Archive size in bytes
        - has_exclusions: Whether files were excluded due to limits
        """
        # Detect relevant files
        files, has_exclusions = self.detect_relevant_files(events, requested_files)
        
        result = {
            "archive_path": None,
            "file_count": len(files),
            "size_bytes": 0,
            "has_exclusions": has_exclusions,
            "delivery_ready": False,
            "error": "",
        }
        
        if not files:
            logger.info("No relevant files for delivery in run %s", run_id[:8])
            return result
        
        # Create archive
        archive_path = self._creator.create_archive(
            files=files,
            description=f"Output from task {run_id[:8]}",
        )
        
        if archive_path:
            size = archive_path.stat().st_size
            result.update({
                "archive_path": str(archive_path),
                "size_bytes": size,
                "delivery_ready": True,
            })
            
            # Track delivery state
            self._delivery_state[run_id] = {
                "archive_path": archive_path,
                "file_count": len(files),
                "created_at": time.time(),
                "delivered": False,
            }
        else:
            result["error"] = "Failed to create archive"
        
        return result

    async def get_size_limit_info(self) -> Dict[str, Any]:
        """Return information about file size limits for the current API."""
        if self._is_local_api:
            limit_mb = 2000
            note = "Local Bot API Server supports files up to ~2 GB."
        else:
            limit_mb = 50
            note = "Cloud Bot API limits files to 50 MB each. For larger files, use a local Bot API Server."
        
        return {
            "max_file_size_bytes": self._max_file_size,
            "max_file_size_mb": limit_mb,
            "is_local_api": self._is_local_api,
            "note": note,
            "max_files_per_response": _MAX_FILES_PER_ARCHIVE,
        }

    async def cleanup(self) -> int:
        """Clean up temporary archives. Returns count of removed files."""
        return await self._creator.cleanup_old_archives()


# --------------------------------------------------------------------------- #
#  File safety validation                                                     #
# --------------------------------------------------------------------------- _

class FilePathValidator:
    """Validates file paths for safe inclusion in archives and deliveries."""

    @staticmethod
    def validate_path(path: Path, allowed_root: Path) -> Tuple[bool, str]:
        """Validate that a path is within the allowed root directory.
        
        Returns (is_valid, error_message).
        """
        try:
            resolved = path.resolve()
            
            # Check if path exists
            if not resolved.exists():
                return False, f"Path does not exist: {path}"
            
            # Check if within allowed root
            try:
                resolved.relative_to(allowed_root.resolve())
                return True, ""
            except ValueError:
                return False, f"Path is outside workspace: {path}"
                
        except OSError as exc:
            return False, f"Invalid path: {exc}"

    @staticmethod
    def validate_filename(filename: str) -> Tuple[bool, str]:
        """Validate that a filename is safe."""
        if not filename:
            return False, "Empty filename"
        
        # Check for null bytes
        if "\x00" in filename:
            return False, "Filename contains null byte"
        
        # Reject path traversal attempts
        if ".." in filename.split("/"):
            return False, "Path traversal detected"
        
        # Reject absolute paths
        if filename.startswith("/") or filename.startswith("\\") or ":" in filename[:2]:
            return False, "Absolute path not allowed"
        
        # Check for control characters
        for char in filename:
            if ord(char) < 32 and char not in ("\t", "\n", "\r"):
                return False, f"Filenames cannot contain control character: {repr(char)}"
        
        return True, ""

    @staticmethod
    def validate_file_size(size_bytes: int, max_bytes: int) -> Tuple[bool, str]:
        """Validate file size against limit."""
        if size_bytes < 0:
            return False, "Invalid file size (negative)"
        
        if size_bytes > max_bytes:
            return False, f"File too large ({size_bytes} > {max_bytes} bytes)"
        
        return True, ""
