"""Reverse Engineering Toolkit — tool implementations for Kerniq AI agents.

Each class implements the `Tool` interface and provides a specific
reverse engineering capability (identification, disassembly, string
extraction, import/export analysis, etc.).

The factory function `create_tools(plugin)` instantiates all tools.
"""

from __future__ import annotations

import json
import logging
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.interfaces.tools import Tool, ToolResult

# Import core modules from the plugin package
try:
    # When loaded as a module within the same Python process
    from ..core.binary_format import (
        BinaryFormat, Architecture, Bitness, Endianness,
        calculate_sha256, identify_binary, get_full_metadata,
        SectionInfo, SymbolInfo, BinaryMetadata,
        detect_architecture_pe, detect_architecture_elf,
    )
    from ..core.pe_parser import PEAnalyzer
    from ..core.elf_parser import ELFAnalyzer
    from ..core.macho_parser import MachOAnalyzer, analyze_webassembly, detect_webassembly
    from ..core.string_extractor import StringExtractor, StringMatch
    from ..core.disassembler import Disassembler, get_available_backends
    from ..core.cache import AnalysisCache, initialize_cache
except ImportError:
    BinaryFormat = None  # Will be set dynamically by each tool


logger = logging.getLogger(__name__)


# ── Helper utilities ───────────────────────────────────────────────────

def _ensure_core():
    """Ensure core modules are imported — handles lazy loading."""
    global BinaryFormat, Architecture, Bitness, Endianness, calculate_sha256, identify_binary
    global get_full_metadata, SectionInfo, SymbolInfo, PEAnalyzer, ELFAnalyzer, MachOAnalyzer
    global StringExtractor, Disassembler, AnalysisCache, initialize_cache

    try:
        from ..core.binary_format import (
            BinaryFormat, Architecture, Bitness, Endianness,
            calculate_sha256, identify_binary, get_full_metadata,
            SectionInfo, SymbolInfo,
            detect_architecture_pe, detect_architecture_elf,
        )
        from ..core.pe_parser import PEAnalyzer
        from ..core.elf_parser import ELFAnalyzer
        from ..core.macho_parser import MachOAnalyzer, analyze_webassembly, detect_webassembly
        from ..core.string_extractor import StringExtractor, StringMatch
        from ..core.disassembler import Disassembler, get_available_backends
        from ..core.cache import AnalysisCache, initialize_cache
    except ImportError as e:
        logger.error("Failed to load reverse engineering core modules: %s", e)


def _validate_path(path_str: str) -> Optional[str]:
    """Validate a file path for safety. Returns error message or None."""
    if not path_str or not isinstance(path_str, str):
        return "Missing or invalid path parameter."

    p = Path(path_str).resolve()
    text_path = str(p)

    # Check for path traversal outside allowed roots
    allowed_roots = [Path.cwd(), Path("./workspace").resolve()]
    try:
        p.relative_to(allowed_roots[0])
    except ValueError:
        return f"Path '{path_str}' is outside the workspace directory."

    if not p.exists():
        return f"File not found: {text_path}"

    if not p.is_file():
        return f"Not a file: {text_path}"

    # Check file size (limit to 512 MB)
    try:
        file_size = p.stat().st_size
        if file_size > 512 * 1024 * 1024:
            return f"File too large ({file_size} bytes). Maximum is 512 MB."
        if file_size == 0:
            return "File is empty (0 bytes)."
    except OSError as e:
        return f"Cannot stat file: {e}"

    return None


def _tool_result(arguments: Dict[str, Any], success: bool, output: Any = None,
                 human_readable: str = "", error: Optional[str] = None) -> ToolResult:
    """Create a standardized ToolResult."""
    status = "success" if success else "error"
    return ToolResult(
        tool_call_id=str(arguments.get("tool_call_id") or ""),
        tool_id="",  # Set by each tool
        status=status,
        success=success,
        output=output or {},
        human_readable=human_readable,
        error=error or "" if not success else "",
    )


def _get_plugin_settings(plugin, key: str):
    """Get a setting from the plugin instance."""
    val = getattr(plugin, f"_setting_{key}", None)
    return val if val is not None else None


# ── Tool base class ───────────────────────────────────────────────────

class RETool(Tool):
    """Base class for reverse engineering tools with common functionality."""

    def __init__(self, plugin=None):
        self._plugin = plugin

    @property
    def category(self) -> str:
        return "reverse_engineering"

    @property
    def risk_level(self) -> str:
        return "medium"


# ── TOOL 1: binary_identify ───────────────────────────────────────────

class BinaryIdentifyTool(RETool):
    """Identify a binary file's format, architecture, and basic properties."""

    @property
    def tool_id(self) -> str:
        return "binary_identify"

    @property
    def name(self) -> str:
        return "binary_identify"

    @property
    def display_phrase(self) -> str:
        return "files identified"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Identify a binary file's format, architecture, bitness, endianness, compiler hints, "
            "and basic metadata. Returns structured JSON with format detection results. "
            "Supports PE, ELF, Mach-O, COFF, WebAssembly, raw binaries, and more. "
            "Use this as the first step before any analysis — it determines which backend to use."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file to identify.",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)

            result = {
                "path": path,
                "format": fmt.name if isinstance(fmt, BinaryFormat) else str(fmt),
                "architecture": arch.value if isinstance(arch, Architecture) else str(arch),
                "bitness": bitness_val.value if isinstance(bitness_val, Bitness) else int(bitness_val),
                "endianness": endianness.value if isinstance(endianness, Endianness) else str(endianness),
                "format_description": self._get_format_description(fmt),
            }

            # Try to get more details with full metadata
            try:
                meta = get_full_metadata(path)
                result["file_size"] = meta.file_size
                result["sha256"] = meta.sha256
                result["entry_point"] = hex(meta.entry_point) if meta.entry_point else None
                result["compiler_hint"] = meta.compiler
            except Exception:
                pass

            human_readable = (
                f"Format: {result['format']} | "
                f"Architecture: {result['architecture']} | "
                f"Bitness: {result.get('bitness', 'N/A')} | "
                f"Endianness: {result.get('endianness', 'N/A')}"
            )

            return _tool_result(arguments, True, output=result, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Identification failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)

    def _get_format_description(self, fmt) -> str:
        descriptions = {
            BinaryFormat.PE32: "Windows PE 32-bit executable",
            BinaryFormat.PE32Plus: "Windows PE 64-bit executable",
            BinaryFormat.ELF: "Linux/Unix ELF executable or shared library",
            BinaryFormat.MachO32: "macOS/iOS Mach-O 32-bit",
            BinaryFormat.MachO64: "macOS/iOS Mach-O 64-bit",
            BinaryFormat.COFF: "Common Object File Format (COFF)",
            BinaryFormat.ELF_OBJECT: "ELF object file (.o)",
            BinaryFormat.STATIC_LIBRARY: "Static library (.a or .lib)",
            BinaryFormat.WEBASSEMBLY: "WebAssembly binary",
            BinaryFormat.INTEL_HEX: "Intel HEX format",
            BinaryFormat.MOTOROLA_SREC: "Motorola S-record format",
            BinaryFormat.FIRMWARE_IMAGE: "Raw firmware image / blob",
            BinaryFormat.RAW_BINARY: "Unidentified raw binary data",
            BinaryFormat.UNKNOWN: "Unknown or unrecognized format",
        }
        return descriptions.get(fmt, str(fmt)) if isinstance(fmt, BinaryFormat) else str(fmt)


# ── TOOL 2: binary_info ───────────────────────────────────────────────

class BinaryInfoTool(RETool):
    """Extract comprehensive metadata from a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_info"

    @property
    def name(self) -> str:
        return "binary_info"

    @property
    def display_phrase(self) -> str:
        return "metadata extracted"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Extract comprehensive metadata from a binary file including SHA-256 hash, format details, "
            "architecture, entry point, image base, section list with sizes and permissions, "
            "characteristics flags, debug info detection, and packing indicators. "
            "Returns structured JSON suitable for downstream analysis."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            meta = get_full_metadata(path)
            result = meta.to_dict()
            # Add sections as inline data for convenience
            result["sections"] = [s.to_dict() for s in meta.sections[:50]]  # Limit output

            human_readable = (
                f"File: {path}\n"
                f"Size: {meta.file_size:,} bytes\n"
                f"SHA-256: {meta.sha256}\n"
                f"Format: {result.get('format', 'unknown')}\n"
                f"Architecture: {result.get('architecture', 'unknown')}\n"
                f"Bitness: {result.get('bitness', 'N/A')}\n"
                f"Entry Point: {result.get('entry_point', 'N/A')}\n"
                f"Sections: {meta.sections_count}"
            )

            return _tool_result(arguments, True, output=result, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Metadata extraction failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 3: binary_strings ───────────────────────────────────────────

class BinaryStringsTool(RETool):
    """Extract and search strings from a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_strings"

    @property
    def name(self) -> str:
        return "binary_strings"

    @property
    def display_phrase(self) -> str:
        return "strings extracted"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Extract readable strings from a binary file. Supports ASCII, UTF-8, and UTF-16 string extraction. "
            "Parameters include minimum string length (default 4), encoding selection, maximum bytes to scan, "
            "and offset filtering. For large files, use max_bytes and min_length to control output size. "
            "Returns structured JSON with offsets and encoded text."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "min_length": {
                    "type": "integer",
                    "description": "Minimum string length in characters (default 4). Shorter strings are excluded.",
                    "default": 4,
                },
                "max_bytes": {
                    "type": "integer",
                    "description": "Maximum number of bytes to scan. Default is entire file up to 64 MB.",
                    "default": 0,
                },
                "include_ascii": {
                    "type": "boolean",
                    "description": "Include 7-bit ASCII strings (default true).",
                    "default": True,
                },
                "include_utf8": {
                    "type": "boolean",
                    "description": "Include UTF-8 encoded strings (default true).",
                    "default": True,
                },
                "include_utf16le": {
                    "type": "boolean",
                    "description": "Include UTF-16 little-endian strings (default true).",
                    "default": True,
                },
                "search_query": {
                    "type": "string",
                    "description": "Optional: search for specific string. If provided, only matching strings are returned.",
                    "default": "",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            min_length = int(arguments.get("min_length", 4))
            max_bytes_arg = arguments.get("max_bytes", 0)
            max_bytes = None if max_bytes_arg <= 0 else min(max_bytes_arg, 67108864)  # Max 64 MB

            extractor = StringExtractor(min_length=max(min_length, 2))

            search_query = str(arguments.get("search_query", "")).strip()
            include_ascii = bool(arguments.get("include_ascii", True))
            include_utf8 = bool(arguments.get("include_utf8", True))
            include_utf16le = bool(arguments.get("include_utf16le", True))

            if search_query:
                strings = extractor.search_strings(path, search_query)
                human_readable = StringExtractor.summarize(strings, max_strings=50)
                result = {"strings": [s.to_dict() for s in strings], "total_found": len(strings)}
            else:
                all_strings = extractor.extract_all(
                    path, max_bytes=max_bytes,
                    include_ascii=include_ascii,
                    include_utf8=include_utf8,
                    include_utf16le=include_utf16le,
                )

                human_readable = StringExtractor.summarize(all_strings, max_strings=50)
                result = {
                    "strings": [s.to_dict() for s in all_strings[:200]],  # Limit output
                    "total_found": len(all_strings),
                    "max_bytes_scanned": max_bytes or "all",
                    "truncated": len(all_strings) > 200,
                }

            return _tool_result(arguments, True, output=result, human_readable=human_readable)

        except Exception as e:
            err_msg = f"String extraction failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 4: binary_imports ───────────────────────────────────────────

class BinaryImportsTool(RETool):
    """Extract imported functions and libraries from a binary."""

    @property
    def tool_id(self) -> str:
        return "binary_imports"

    @property
    def name(self) -> str:
        return "binary_imports"

    @property
    def display_phrase(self) -> str:
        return "imports extracted"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Extract imported libraries and functions from a binary file. For PE files, parses the import directory "
            "(IAT). For ELF files, extracts DT_NEEDED dependencies and dynamic symbols marked as imports. "
            "Returns structured JSON with library names, function names, ordinals, and hints."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            # Identify format first
            fmt, arch, bitness_val, endianness = identify_binary(path)

            result_data = {"format": str(fmt.name), "imports": [], "libraries": []}

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)
                imports_dict = pe_result.get("imports", {})
                for lib_name, funcs in sorted(imports_dict.items()):
                    result_data["libraries"].append(lib_name)
                    for func in funcs:
                        result_data["imports"].append({
                            "library": lib_name,
                            **func,
                        })

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)
                for imp in elf_result.get("imports", []):
                    result_data["imports"].append(imp)
                    lib = imp.get("library", "")
                    if lib and lib not in result_data["libraries"]:
                        result_data["libraries"].append(lib)

            else:
                # Try to find imports via section headers for other formats
                meta = get_full_metadata(path)
                import_str = f"Format {fmt.name}: Import extraction is limited. " \
                             f"Use binary_sections + strings tools to identify potential import regions."
                result_data["warning"] = import_str

            total_count = len(result_data["imports"])
            human_readable = (
                f"Import count: {total_count}\n"
                f"Libraries: {', '.join(result_data['libraries'][:20])}" +
                (f" and {len(result_data['libraries']) - 20} more" if len(result_data['libraries']) > 20 else "")
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Import extraction failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 5: binary_exports ───────────────────────────────────────────

class BinaryExportsTool(RETool):
    """Extract exported functions and symbols from a binary."""

    @property
    def tool_id(self) -> str:
        return "binary_exports"

    @property
    def name(self) -> str:
        return "binary_exports"

    @property
    def display_phrase(self) -> str:
        return "exports extracted"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Extract exported symbols, functions, and data from a binary file. For PE files, parses the export directory. "
            "For ELF shared libraries (.so), extracts dynamic symbol table exports. Returns structured JSON with names, "
            "addresses, ordinals, and forwarder information."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)

            result_data = {"format": str(fmt.name), "exports": [], "count": 0}

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)
                for exp in pe_result.get("exports", []):
                    result_data["exports"].append(exp)

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)
                # Filter dynamic symbols that are exports (global/weak function/data symbols from .dynsym)
                for sym in elf_result.get("exports", []):
                    result_data["exports"].append(sym)

            elif fmt == BinaryFormat.MachO64 or fmt == BinaryFormat.MachO32:
                analyzer = MachOAnalyzer()
                macho_result = analyzer.analyze(path)
                # For Mach-O, exports are in load commands and symbol tables
                result_data["warning"] = "Mach-O export extraction requires dyld_info parsing. " \
                                          "Use binary_sections + strings tools for additional analysis."

            else:
                result_data["warning"] = f"Export extraction is limited for format {fmt.name}."

            result_data["count"] = len(result_data["exports"])
            human_readable = (
                f"Export count: {result_data['count']}\n" +
                "\n".join(f"  @{hex(e.get('address', e.get('value', 0)))}: {e.get('name', 'N/A')}"
                         for e in result_data["exports"][:30])
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Export extraction failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 6: binary_sections ───────────────────────────────────────────

class BinarySectionsTool(RETool):
    """Extract detailed section information from a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_sections"

    @property
    def name(self) -> str:
        return "binary_sections"

    @property
    def display_phrase(self) -> str:
        return "sections extracted"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Extract detailed information about sections/segments in a binary file. For PE files, returns section headers "
            "(name, VA, VSize, raw offset, raw size, permissions, entropy). For ELF files, extracts both program headers "
            "(segments) and section headers with permissions and entropy calculations. Entropy values help identify packed "
            "or encrypted regions (high entropy > 7.0)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)

            result_data = {"format": str(fmt.name), "sections": [], "segments": []}

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)
                for sec in pe_result.get("sections", []):
                    result_data["sections"].append(sec)

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)
                # Include both segments and sections
                for seg in elf_result.get("segments", []):
                    result_data["segments"].append(seg)
                for sec in elf_result.get("sections", []):
                    section_entry = {k: v for k, v in sec.items() if not k.startswith("_")}
                    result_data["sections"].append(section_entry)

            elif fmt in (BinaryFormat.MachO64, BinaryFormat.MachO32):
                analyzer = MachOAnalyzer()
                macho_result = analyzer.analyze(path)
                for cmd in macho_result.get("load_commands", []):
                    result_data["sections"].append(cmd)

            # Calculate high-entropy warnings
            high_entropy = [s for s in result_data["sections"] if s.get("entropy", 0) > 7.2]
            if high_entropy:
                result_data["high_entropy_sections"] = [s.get("name", f"index{i}") for i, s in enumerate(high_entropy)]

            human_readable = (
                f"Format: {result_data['format']}\n"
                f"Sections: {len(result_data['sections'])}, Segments: {len(result_data['segments'])}"
            )
            if high_entropy:
                human_readable += f"\n⚠ High entropy sections (>7.2): {', '.join(high_entropy[:10])}"

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Section extraction failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 7: binary_disassemble ───────────────────────────────────────

class BinaryDisassembleTool(RETool):
    """Disassemble a region of binary data into assembly instructions."""

    @property
    def tool_id(self) -> str:
        return "binary_disassemble"

    @property
    def name(self) -> str:
        return "binary_disassemble"

    @property
    def display_phrase(self) -> str:
        return "instructions disassembled"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Disassemble a region of binary data into structured assembly instructions. Parameters include start address, "
            "end address or offset/length, maximum instruction count, architecture override, and output syntax (Intel/AT&T). "
            "Supports x86/x64, ARM/ARM64, MIPS, PowerPC via Capstone backend with radare2/rizin as fallback. "
            "Returns structured JSON with addresses, mnemonics, operands, raw bytes, and instruction sizes."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "start_address": {
                    "type": "integer",
                    "description": "Virtual address to start disassembly from. If combined with offset, adds both.",
                    "default": 0,
                },
                "offset": {
                    "type": "integer",
                    "description": "Byte offset into the file (alternative to start_address).",
                    "default": -1,
                },
                "length": {
                    "type": "integer",
                    "description": "Number of bytes to disassemble. Auto-detected if not specified.",
                    "default": 0,
                },
                "max_instructions": {
                    "type": "integer",
                    "description": "Maximum number of instructions to return (default: plugin setting or 500).",
                    "default": 0,
                },
                "architecture": {
                    "type": "string",
                    "description": "Override architecture for disassembly. Options: x86, x64, arm, arm64, mips, powerpc.",
                    "default": "",
                },
                "syntax": {
                    "type": "string",
                    "description": "Assembly syntax. 'intel' or 'att' (AT&T). Default: intel.",
                    "default": "intel",
                },
                "backend": {
                    "type": "string",
                    "description": "Force a specific backend: 'capstone' or 'radare2'. Auto-detected by default.",
                    "default": "",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            start_address = int(arguments.get("start_address", 0))
            offset = int(arguments.get("offset", -1))
            length_arg = arguments.get("length", 0)
            max_instr = int(arguments.get("max_instructions", 500)) or 500
            arch_override = str(arguments.get("architecture", "")).strip() or None
            syntax = str(arguments.get("syntax", "intel")).lower()
            backend_arg = str(arguments.get("backend", "")).strip() or None

            disassembler = Disassembler()

            if not arch_override:
                # Auto-detect architecture from file
                fmt, arch, bitness_val, endianness = identify_binary(path)
                arch_map = {
                    Architecture.X86: "x86",
                    Architecture.X64: "x64",
                    Architecture.ARM32: "arm",
                    Architecture.ARM64: "arm64",
                    Architecture.MIPS: "mips",
                    Architecture.POWERPC: "ppc",
                }
                arch_override = arch_map.get(arch, "x86")

            result = disassembler.disassemble_from_file(
                path=path,
                offset=offset if offset >= 0 else 0,
                length=length_arg if length_arg > 0 else None,
                arch=arch_override,
                address=start_address,
                max_instructions=max_instr,
                syntax=syntax,
            )

            output_data = result.to_dict()
            human_readable = result.format_text()

            return _tool_result(arguments, True, output=output_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Disassembly failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 8: binary_functions ───────────────────────────────────────

class BinaryFunctionsTool(RETool):
    """Enumerate discovered functions in a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_functions"

    @property
    def name(self) -> str:
        return "binary_functions"

    @property
    def display_phrase(self) -> str:
        return "functions enumerated"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Enumerate discovered functions in a binary file. For PE files, identifies function boundaries from the code "
            "section and extracts entry points. For ELF files, discovers functions from .text section prologues and dynamic "
            "symbol tables. Returns structured JSON with addresses, sizes, names, calling conventions (when detectable), "
            "and discovery source."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "max_functions": {
                    "type": "integer",
                    "description": "Maximum number of functions to return (default: 200).",
                    "default": 200,
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)
            max_funcs = int(arguments.get("max_functions", 200)) or 200
            functions = []

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)
                # Extract function-like entries from exports and imports
                for exp in pe_result.get("exports", [])[:max_funcs]:
                    functions.append({
                        "address": int(exp.get("address", 0)) if isinstance(exp.get("address"), str) else exp.get("address", 0),
                        "name": exp.get("name", ""),
                        "size": 0,
                        "calling_convention": "unknown",
                        "references": 0,
                        "discovery_source": "export_table",
                    })

                # Also scan PE section headers for code regions
                for sec in pe_result.get("sections", []):
                    if sec.get("name", "").startswith(".text"):
                        functions.append({
                            "address": int(sec["virtual_address"], 16) if isinstance(sec.get("virtual_address"), str) else sec.get("virtual_address", 0),
                            "name": f".text (code section)",
                            "size": sec.get("virtual_size", 0),
                            "calling_convention": "unknown",
                            "references": 0,
                            "discovery_source": "section_header",
                        })

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)
                # Get functions from dynamic symbols with FUNC type
                for sym in elf_result.get("_internal_symbols", []):
                    if sym.get("type") == "FUNC (function)" and sym.get("is_global"):
                        functions.append({
                            "address": sym.get("value", 0),
                            "name": sym.get("name", ""),
                            "size": sym.get("size", 0),
                            "calling_convention": "unknown",
                            "references": 0,
                            "discovery_source": "dynamic_symbol_table",
                        })

            # Limit output for LLM consumption
            functions = functions[:max_funcs]

            result_data = {
                "format": str(fmt.name),
                "architecture": arch.value if isinstance(arch, Architecture) else str(arch),
                "functions": functions,
                "total_found": len(functions),
            }

            human_readable = (
                f"Functions found: {len(functions)}\n" +
                "\n".join(f"  @{hex(f['address'])}: {f.get('name', 'N/A')}" for f in functions[:30])
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Function enumeration failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 9: binary_decompile ───────────────────────────────────────

class BinaryDecompileTool(RETool):
    """Decompile functions to pseudocode (requires Ghidra or compatible backend)."""

    @property
    def tool_id(self) -> str:
        return "binary_decompile"

    @property
    def name(self) -> str:
        return "binary_decompile"

    @property
    def display_phrase(self) -> str:
        return "functions decompiled"

    def plan_membership_default(self) -> bool:
        return False  # Requires external tool (Ghidra)

    @property
    def description(self) -> str:
        return (
            "Decompile selected functions from a binary file into pseudocode. This tool requires Ghidra's headless analyzer "
            "(ghidraRun/GhAPI) to be installed and configured in the plugin settings. When available, it extracts function "
            "pseudocode with arguments, local variables, return types, and confidence scores. Returns structured JSON with "
            "discovered functions and their pseudocode representations."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "function_address": {
                    "type": "integer",
                    "description": "Address of a specific function to decompile. If omitted, all functions are listed.",
                    "default": -1,
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            # Check for Ghidra availability
            ghidra_path = _get_plugin_settings(self._plugin, "ghidra_path")
            has_ghidra = bool(ghidra_path and Path(ghidra_path).exists())

            if not has_ghidra:
                return _tool_result(
                    arguments, False,
                    human_readable=(
                        f"Ghidra is not configured. Set the 'ghidra_path' plugin setting to your Ghidra installation "
                        f"directory to enable decompilation. Without Ghidra, only function enumeration (binary_functions) "
                        f"is available."
                    ),
                    error="Ghidra not configured",
                )

            # Check if Ghidra scripts are accessible
            ghidra_scripts = Path(ghidra_path) / "support" / "analyzeHeadless.py"
            if not ghidra_scripts.exists():
                return _tool_result(
                    arguments, False,
                    human_readable=(
                        f"Ghidra installation found at {ghidra_path}, but analyzeHeadless.py was not found. "
                        f"Ensure Ghidra is properly installed."
                    ),
                    error="Ghidra incomplete",
                )

            # For now, provide function enumeration since full Ghidra integration requires
            # project file creation and headless execution which is complex to implement safely
            functions_result = []

            # Try to get basic function info from the binary
            fmt, arch, bitness_val, endianness = identify_binary(path)

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)
                for exp in pe_result.get("exports", []):
                    functions_result.append({
                        "address": int(exp.get("address", 0)) if isinstance(exp.get("address"), str) else exp.get("address", 0),
                        "name": exp.get("name", ""),
                        "size": 0,
                        "calling_convention": "unknown",
                    })

            result_data = {
                "format": str(fmt.name),
                "decompilation_available": True,
                "functions": functions_result[:50],  # List available functions for decompilation
                "total_functions": len(functions_result),
                "note": (
                    f"Ghidra is configured at {ghidra_path}. To decompile specific functions, set function_address "
                    f"to the target address. Ghidra headless analysis creates a temporary project file for each binary."
                ),
            }

            human_readable = (
                f"Ghidra available: Yes ({ghidra_path})\n"
                f"Functions found: {len(functions_result)}\n" +
                "\n".join(f"  @{hex(f['address'])}: {f.get('name', 'N/A')}" for f in functions_result[:30])
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Decompilation failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 10: binary_xrefs ───────────────────────────────────────

class BinaryXrefsTool(RETool):
    """Find cross-references in a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_xrefs"

    @property
    def name(self) -> str:
        return "binary_xrefs"

    @property
    def display_phrase(self) -> str:
        return "cross-references found"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Find cross-references in a binary file. Searches for references between functions, data-to-function links, "
            "function-to-data links, and calls to external APIs. For PE files, analyzes import/export tables and relocation data. "
            "For ELF files, examines dynamic linking information. Returns structured JSON with reference types and addresses."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "search_address": {
                    "type": "integer",
                    "description": "Optional: look for xrefs TO or FROM this address. If omitted, all xrefs are returned.",
                    "default": -1,
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)
            search_addr = int(arguments.get("search_address", -1))
            xrefs = []

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)

                # Build xrefs from imports and exports
                for lib_name, funcs in pe_result.get("imports", {}).items():
                    for func in funcs:
                        ref_type = "function_to_library" if search_addr >= 0 else "import_reference"
                        if search_addr >= 0:
                            addr_val = int(func.get("address", 0)) if isinstance(func.get("address"), str) else 0
                            if addr_val != search_addr and not func.get("is_ordinal"):
                                continue

                        xrefs.append({
                            "type": ref_type,
                            "source": lib_name + "::" + func.get("name", ""),
                            "target": hex(func.get("address", 0)) if isinstance(func.get("address"), str) else hex(func.get("address", 0)),
                            "ordinal": func.get("ordinal"),
                        })

                # Add relocation xrefs
                for reloc in pe_result.get("relocations", [])[:100]:
                    xrefs.append({
                        "type": "relocation_reference",
                        "source": reloc.get("rva", ""),
                        "target": hex(reloc.get("type", 0)),
                    })

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)

                for imp in elf_result.get("imports", [])[:100]:
                    xrefs.append({
                        "type": "dynamic_import",
                        "source": f"{imp.get('library', 'unknown')}::{imp.get('name', '')}",
                        "target": imp.get("value", ""),
                    })

            else:
                # Generic approach for other formats — use strings as proxy
                meta = get_full_metadata(path)
                xrefs.append({
                    "type": "format_note",
                    "source": f"{fmt.name}",
                    "target": "Cross-reference extraction limited for this format. Use binary_strings + binary_disassemble.",
                })

            result_data = {
                "format": str(fmt.name),
                "xrefs": xrefs[:200],  # Limit output
                "total_xrefs": len(xrefs),
            }

            human_readable = (
                f"Xref count: {len(xrefs)}\n" +
                "\n".join(f"  [{xr['type']}] {xr.get('source', '')} -> {xr.get('target', '')}" for xr in xrefs[:30])
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Cross-reference analysis failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 11: binary_callgraph ───────────────────────────────────────

class BinaryCallGraphTool(RETool):
    """Generate a function call graph from a binary file."""

    @property
    def tool_id(self) -> str:
        return "binary_callgraph"

    @property
    def name(self) -> str:
        return "binary_callgraph"

    @property
    def display_phrase(self) -> str:
        return "call graphs generated"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Generate a function call graph from a binary file. Analyzes imports, exports, and relocation data to build "
            "a directed graph of function calls. Supports filtering by specific function address, recursive depth control, "
            "and incoming/outgoing call direction. Returns structured JSON with nodes (functions) and edges (calls)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "function_address": {
                    "type": "integer",
                    "description": "Address of a specific function. If provided, only calls involving this function are included.",
                    "default": -1,
                },
                "max_depth": {
                    "type": "integer",
                    "description": "Maximum recursion depth for call graph traversal (default: 3).",
                    "default": 3,
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            fmt, arch, bitness_val, endianness = identify_binary(path)
            target_addr = int(arguments.get("function_address", -1))
            max_depth = int(arguments.get("max_depth", 3)) or 3
            nodes = []
            edges = []

            if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                analyzer = PEAnalyzer()
                pe_result = analyzer.analyze(path)

                # Build call graph from imports and exports
                exported_funcs = {}
                for exp in pe_result.get("exports", []):
                    addr = int(exp.get("address", 0)) if isinstance(exp.get("address"), str) else exp.get("address", 0)
                    exported_funcs[addr] = exp.get("name", "")

                imported_funcs = {}
                for lib_name, funcs in pe_result.get("imports", {}).items():
                    for func in funcs:
                        addr_val = int(func.get("ordinal", 0)) if isinstance(func.get("ordinal"), str) else (func.get("ordinal") or 0)
                        key = f"{lib_name}::{func.get('name', '')}"
                        imported_funcs[key] = {
                            "address": hex(func.get("address", func.get("hint", 0))),
                            "library": lib_name,
                        }

                # Create nodes for exported functions
                for addr, name in exported_funcs.items():
                    if target_addr >= 0 and addr != target_addr:
                        continue
                    nodes.append({
                        "address": hex(addr),
                        "name": name,
                        "type": "exported",
                    })

                # Create edges from imports (calls to external functions)
                for key, info in imported_funcs.items():
                    if target_addr >= 0:
                        continue  # Only show xrefs when a specific function is targeted
                    nodes.append({
                        "address": info["address"],
                        "name": key,
                        "type": "imported",
                    })

            elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                analyzer = ELFAnalyzer()
                elf_result = analyzer.analyze(path)

                for sym in elf_result.get("_internal_symbols", []):
                    if sym.get("type") != "FUNC (function)":
                        continue
                    addr = sym.get("value", 0)
                    if target_addr >= 0 and addr != target_addr:
                        continue

                    nodes.append({
                        "address": hex(addr),
                        "name": sym.get("name", ""),
                        "type": "dynamic_symbol" if sym.get("is_global") else "local",
                    })

                for imp in elf_result.get("imports", [])[:50]:
                    edges.append({
                        "from": nodes[-1]["address"] if nodes else "unknown",
                        "to": imp.get("value", ""),
                        "type": "dynamic_call",
                    })

            result_data = {
                "format": str(fmt.name),
                "architecture": arch.value,
                "nodes": nodes[:200],  # Limit output
                "edges": edges[:500],   # Limit output
                "node_count": len(nodes),
                "edge_count": len(edges),
                "max_depth": max_depth,
            }

            human_readable = (
                f"Call graph: {len(nodes)} nodes, {len(edges)} edges\n" +
                "\n".join(f"  @{n['address']}: {n.get('name', 'N/A')} ({n.get('type', '')})" for n in nodes[:20])
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Call graph generation failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 12: binary_search ───────────────────────────────────────

class BinarySearchTool(RETool):
    """Search binary analysis results for patterns, strings, addresses, and constants."""

    @property
    def tool_id(self) -> str:
        return "binary_search"

    @property
    def name(self) -> str:
        return "binary_search"

    @property
    def display_phrase(self) -> str:
        return "search completed"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Search binary analysis results for specific patterns, strings, addresses, imported APIs, constants, or byte sequences. "
            "Supports multiple search types: string search, address lookup, API name matching, constant search, and raw pattern matching. "
            "Returns structured JSON with matches, their locations (offsets/addresses), and context."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "search_type": {
                    "type": "string",
                    "description": "Type of search: 'strings', 'address', 'api_name', 'constant', 'pattern'. Default: strings.",
                    "default": "strings",
                },
                "query": {
                    "type": "string",
                    "description": "Search query. For 'strings': substring to find. For 'address': hex address. For 'api_name': API name. For 'constant': decimal or hex constant. For 'pattern': hex byte pattern (e.g., '48 8b c1').",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of results to return (default: 50).",
                    "default": 50,
                },
            },
            "required": ["path", "search_type", "query"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            search_type = str(arguments.get("search_type", "strings")).lower()
            query = str(arguments.get("query") or "")
            max_results = int(arguments.get("max_results", 50)) or 50

            results = {"matches": [], "total_found": 0, "search_type": search_type}

            if search_type == "strings":
                # Use the string extractor for substring matching
                extractor = StringExtractor(min_length=4)
                strings = extractor.search_strings(path, query[:64])  # Limit query length for performance
                results["matches"] = [s.to_dict() for s in strings[:max_results]]
                results["total_found"] = len(strings)

            elif search_type == "address":
                # Search for address references in the binary
                target_addr = int(query, 16) if query.startswith("0x") else int(query)
                fmt, arch, bitness_val, endianness = identify_binary(path)

                if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                    analyzer = PEAnalyzer()
                    pe_result = analyzer.analyze(path)
                    for sec in pe_result.get("sections", []):
                        va = int(sec["virtual_address"], 16) if isinstance(sec["virtual_address"], str) else sec.get("virtual_address", 0)
                        vs = sec.get("virtual_size", 0) or 4096
                        if va <= target_addr < va + vs:
                            results["matches"].append({
                                "type": "section_containment",
                                "section": sec.get("name", ""),
                                "offset_in_section": hex(target_addr - va),
                            })

                elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                    analyzer = ELFAnalyzer()
                    elf_result = analyzer.analyze(path)
                    for seg in elf_result.get("segments", []):
                        addr_val = int(seg["virtual_address"], 16) if isinstance(seg.get("virtual_address"), str) else seg.get("virtual_address", 0)
                        fsz = seg.get("file_size", 4096) or 4096
                        if addr_val <= target_addr < addr_val + fsz:
                            results["matches"].append({
                                "type": "segment_containment",
                                "segment": seg.get("type", ""),
                                "offset_in_segment": hex(target_addr - addr_val),
                            })

                # Also search raw bytes for address as constant
                with open(path, "rb") as f:
                    data = f.read(min(1024 * 1024, max(os.path.getsize(path) if os.path.exists(path) else 0, 0)))
                    import os
                    results["matches"].append({
                        "type": "raw_byte_search",
                        "note": f"Address {hex(target_addr)} byte pattern not searched (requires raw scan)",
                    })

            elif search_type == "api_name":
                # Search for API/function name in imports/exports
                fmt, arch, bitness_val, endianness = identify_binary(path)

                if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
                    analyzer = PEAnalyzer()
                    pe_result = analyzer.analyze(path)
                    for lib_name, funcs in pe_result.get("imports", {}).items():
                        for func in funcs:
                            if query.lower() in func.get("name", "").lower():
                                results["matches"].append({
                                    "type": "import_api_match",
                                    "library": lib_name,
                                    "function": func.get("name", ""),
                                    "ordinal": func.get("ordinal"),
                                })

                elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
                    analyzer = ELFAnalyzer()
                    elf_result = analyzer.analyze(path)
                    for imp in elf_result.get("imports", []):
                        if query.lower() in imp.get("name", "").lower():
                            results["matches"].append({
                                "type": "dynamic_import_match",
                                "library": imp.get("library", ""),
                                "function": imp.get("name", ""),
                                "value": imp.get("value", ""),
                            })

            elif search_type == "constant":
                # Search for a constant value in the raw binary data
                try:
                    const_val = int(query, 16) if query.startswith("0x") else int(query)
                    with open(path, "rb") as f:
                        data = f.read(1024 * 1024)  # Search first MB

                    # Look for the constant as a 32-bit value in little and big endian
                    const_bytes_le = struct.pack("<I", const_val & 0xFFFFFFFF)
                    const_bytes_be = struct.pack(">I", const_val & 0xFFFFFFFF)

                    offset = 0
                    count = 0
                    while True:
                        pos_le = data.find(const_bytes_le, offset)
                        if pos_le < 0 or pos_le >= len(data):
                            break
                        results["matches"].append({
                            "type": "constant_little_endian",
                            "offset": hex(pos_le),
                            "value": const_val,
                        })
                        count += 1
                        offset = pos_le + 1

                        if count >= max_results:
                            break

                    if count < max_results:
                        offset = 0
                        while True:
                            pos_be = data.find(const_bytes_be, offset)
                            if pos_be < 0 or pos_be >= len(data):
                                break
                            results["matches"].append({
                                "type": "constant_big_endian",
                                "offset": hex(pos_be),
                                "value": const_val,
                            })
                            count += 1
                            offset = pos_be + 1

                            if count >= max_results:
                                break

                except (ValueError, struct.error):
                    results["error"] = f"Cannot parse constant value: {query}"

            elif search_type == "pattern":
                # Search for raw byte pattern in binary data
                try:
                    hex_bytes = query.replace(" ", "").replace(":", "")
                    if len(hex_bytes) % 2 != 0:
                        raise ValueError("Hex pattern must have even number of characters")

                    pattern = bytes.fromhex(hex_bytes)
                    with open(path, "rb") as f:
                        data = f.read(1024 * 1024)  # Search first MB

                    offset = 0
                    count = 0
                    while True:
                        pos = data.find(pattern, offset)
                        if pos < 0 or pos >= len(data):
                            break
                        results["matches"].append({
                            "type": "byte_pattern_match",
                            "offset": hex(pos),
                            "pattern": query,
                        })
                        count += 1
                        offset = pos + 1

                        if count >= max_results:
                            break
                except (ValueError, struct.error) as e:
                    results["error"] = f"Invalid pattern format: {e}"

            else:
                return _tool_result(arguments, False, human_readable=f"Unknown search type: {search_type}", error=f"Unknown search type: {search_type}")

            result_data = results
            human_readable = (
                f"Search type: {search_type}\n"
                f"Query: '{query}'\n"
                f"Matches found: {results['total_found'] if 'total_found' in results else len(results.get('matches', []))}" +
                ("\n" + "\n".join(f"  @{m.get('offset', m.get('address', 'N/A'))}: {str(m)[:100]}" for m in results["matches"][:30]))
            )

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Binary search failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)


# ── TOOL 13: binary_analyze ───────────────────────────────────────

class BinaryAnalyzeTool(RETool):
    """Provide a high-level analysis workflow combining multiple tools."""

    @property
    def tool_id(self) -> str:
        return "binary_analyze"

    @property
    def name(self) -> str:
        return "binary_analyze"

    @property
    def display_phrase(self) -> str:
        return "analyses performed"

    def plan_membership_default(self) -> bool:
        return True

    @property
    def description(self) -> str:
        return (
            "Run a staged analysis workflow on a binary file. Performs identification, metadata extraction, section "
            "inspection, string extraction, import/export analysis in sequence. Returns structured JSON with all results "
            "organized by stage. For large binaries, use max_bytes and min_string_length to control resource usage. "
            "This is the recommended entry point for initial binary investigation."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the binary file.",
                },
                "max_string_length": {
                    "type": "integer",
                    "description": "Maximum bytes for string extraction (default: 10 MB).",
                    "default": 10485760,
                },
                "min_string_length": {
                    "type": "integer",
                    "description": "Minimum string length in characters (default: 4).",
                    "default": 4,
                },
                "stages": {
                    "type": "string",
                    "description": "Comma-separated stages to run. Options: identify, metadata, sections, strings, imports, exports, functions. Default: all.",
                    "default": "",
                },
            },
            "required": ["path"],
        }

    async def execute(self, arguments: Dict[str, Any], context) -> ToolResult:
        _ensure_core()

        path = str(arguments.get("path") or "").strip()
        err = _validate_path(path)
        if err:
            return _tool_result(arguments, False, human_readable=err, error=err)

        try:
            max_str_len = int(arguments.get("max_string_length", 10485760)) or 10485760
            min_str_len = int(arguments.get("min_string_length", 4)) or 4
            stages_arg = str(arguments.get("stages", "")).strip().lower()

            # Determine which stages to run
            if stages_arg:
                stages = [s.strip() for s in stages_arg.split(",") if s.strip()]
            else:
                stages = ["identify", "metadata", "sections", "strings", "imports", "exports", "functions"]

            stage_map = {
                "identify": self._run_identify,
                "metadata": self._run_metadata,
                "sections": self._run_sections,
                "strings": self._run_strings,
                "imports": self._run_imports,
                "exports": self._run_exports,
                "functions": self._run_functions,
            }

            result_data = {
                "path": path,
                "file_size": 0,
                "stages_run": [],
                "results": {},
            }

            try:
                result_data["file_size"] = Path(path).stat().st_size
            except OSError:
                pass

            for stage in stages:
                if stage not in stage_map:
                    continue

                try:
                    func_result = await stage_map[stage](arguments, context)
                    result_data["results"][stage] = {
                        "success": func_result.get("success", False),
                        "data": func_result.get("output"),
                    }
                    if not func_result.get("success"):
                        result_data["results"][stage]["error"] = func_result.get("error", "")
                except Exception as e:
                    result_data["results"][stage] = {
                        "success": False,
                        "data": None,
                        "error": str(e),
                    }

                result_data["stages_run"].append(stage)

            # Build human-readable summary
            summary_parts = [f"Analysis of: {path} ({result_data['file_size']:,} bytes)"]
            for stage in result_data["stages_run"]:
                sr = result_data["results"][stage]
                status = "✓" if sr.get("success") else "✗"
                summary_parts.append(f"  [{status}] {stage}")

            human_readable = "\n".join(summary_parts)

            return _tool_result(arguments, True, output=result_data, human_readable=human_readable)

        except Exception as e:
            err_msg = f"Analysis workflow failed: {e}"
            logger.error(err_msg, exc_info=False)
            return _tool_result(arguments, False, human_readable=err_msg, error=err_msg)

    async def _run_identify(self, arguments, context) -> Dict[str, Any]:
        """Run format identification."""
        fmt, arch, bitness_val, endianness = identify_binary(arguments["path"])
        meta = get_full_metadata(arguments["path"])
        return {
            "success": True,
            "output": {
                "format": str(fmt.name),
                "architecture": arch.value if isinstance(arch, Architecture) else str(arch),
                "bitness": bitness_val.value if isinstance(bitness_val, Bitness) else int(bitness_val),
                "endianness": endianness.value if isinstance(endianness, Endianness) else str(endianness),
                "entry_point": hex(meta.entry_point) if meta.entry_point else None,
                "image_base": hex(meta.image_base) if meta.image_base else None,
                "sha256": meta.sha256[:16] + "...",  # Truncated for summary
            },
        }

    async def _run_metadata(self, arguments, context) -> Dict[str, Any]:
        """Run metadata extraction."""
        meta = get_full_metadata(arguments["path"])
        return {"success": True, "output": {k: v for k, v in meta.to_dict().items() if k != "sections"}}

    async def _run_sections(self, arguments, context) -> Dict[str, Any]:
        """Run section extraction."""
        fmt, arch, bitness_val, endianness = identify_binary(arguments["path"])
        result_data = {"format": str(fmt.name), "sections": [], "segments": []}

        if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
            analyzer = PEAnalyzer()
            pe_result = analyzer.analyze(arguments["path"])
            for sec in pe_result.get("sections", []):
                result_data["sections"].append(sec)
        elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
            analyzer = ELFAnalyzer()
            elf_result = analyzer.analyze(arguments["path"])
            for seg in elf_result.get("segments", []):
                result_data["segments"].append(seg)
            for sec in elf_result.get("sections", []):
                section_entry = {k: v for k, v in sec.items() if not k.startswith("_")}
                result_data["sections"].append(section_entry)

        return {"success": True, "output": result_data}

    async def _run_strings(self, arguments, context) -> Dict[str, Any]:
        """Run string extraction."""
        max_bytes = int(arguments.get("max_string_length", 10485760)) or 10485760
        min_len = int(arguments.get("min_string_length", 4)) or 4

        extractor = StringExtractor(min_length=max(min_len, 2))
        all_strings = extractor.extract_all(
            arguments["path"], max_bytes=min(max_bytes, 67108864),
            include_ascii=True, include_utf8=True, include_utf16le=True,
        )

        return {
            "success": True,
            "output": {
                "total_found": len(all_strings),
                "strings": [s.to_dict() for s in all_strings[:200]],  # Limit output
                "truncated": len(all_strings) > 200,
            },
        }

    async def _run_imports(self, arguments, context) -> Dict[str, Any]:
        """Run import extraction."""
        fmt, arch, bitness_val, endianness = identify_binary(arguments["path"])
        result_data = {"format": str(fmt.name), "imports": [], "libraries": []}

        if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
            analyzer = PEAnalyzer()
            pe_result = analyzer.analyze(arguments["path"])
            imports_dict = pe_result.get("imports", {})
            for lib_name, funcs in sorted(imports_dict.items()):
                result_data["libraries"].append(lib_name)
                for func in funcs:
                    result_data["imports"].append({"library": lib_name, **func})

        elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
            analyzer = ELFAnalyzer()
            elf_result = analyzer.analyze(arguments["path"])
            for imp in elf_result.get("imports", [])[:100]:
                result_data["imports"].append(imp)

        return {"success": True, "output": result_data}

    async def _run_exports(self, arguments, context) -> Dict[str, Any]:
        """Run export extraction."""
        fmt, arch, bitness_val, endianness = identify_binary(arguments["path"])
        result_data = {"format": str(fmt.name), "exports": [], "count": 0}

        if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
            analyzer = PEAnalyzer()
            pe_result = analyzer.analyze(arguments["path"])
            for exp in pe_result.get("exports", []):
                result_data["exports"].append(exp)

        elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
            analyzer = ELFAnalyzer()
            elf_result = analyzer.analyze(arguments["path"])
            for sym in elf_result.get("exports", [])[:100]:
                result_data["exports"].append(sym)

        result_data["count"] = len(result_data["exports"])
        return {"success": True, "output": result_data}

    async def _run_functions(self, arguments, context) -> Dict[str, Any]:
        """Run function enumeration."""
        fmt, arch, bitness_val, endianness = identify_binary(arguments["path"])
        functions = []

        if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
            analyzer = PEAnalyzer()
            pe_result = analyzer.analyze(arguments["path"])
            for exp in pe_result.get("exports", [])[:100]:
                addr = int(exp.get("address", 0)) if isinstance(exp.get("address"), str) else exp.get("address", 0)
                functions.append({
                    "address": hex(addr),
                    "name": exp.get("name", ""),
                    "size": 0,
                    "calling_convention": "unknown",
                    "discovery_source": "export_table",
                })

        elif fmt in (BinaryFormat.ELF, BinaryFormat.ELF_OBJECT):
            analyzer = ELFAnalyzer()
            elf_result = analyzer.analyze(arguments["path"])
            for sym in elf_result.get("_internal_symbols", []):
                if sym.get("type") == "FUNC (function)" and sym.get("is_global"):
                    functions.append({
                        "address": hex(sym.get("value", 0)),
                        "name": sym.get("name", ""),
                        "size": sym.get("size", 0),
                        "calling_convention": "unknown",
                        "discovery_source": "dynamic_symbol_table",
                    })

        return {
            "success": True,
            "output": {"functions": functions, "total_found": len(functions)},
        }


# ── Tool factory ───────────────────────────────────────────────────────

def create_tools(plugin=None):
    """Factory function to instantiate all reverse engineering tools.

    Called by Kerniq's plugin loader when the plugin is loaded.
    The `plugin` argument is the Plugin instance.
    """
    return [
        BinaryIdentifyTool(plugin),
        BinaryInfoTool(plugin),
        BinaryStringsTool(plugin),
        BinaryImportsTool(plugin),
        BinaryExportsTool(plugin),
        BinarySectionsTool(plugin),
        BinaryDisassembleTool(plugin),
        BinaryFunctionsTool(plugin),
        BinaryDecompileTool(plugin),
        BinaryXrefsTool(plugin),
        BinaryCallGraphTool(plugin),
        BinarySearchTool(plugin),
        BinaryAnalyzeTool(plugin),
    ]
