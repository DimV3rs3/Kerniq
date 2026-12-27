"""Mach-O (Mac OS / iOS object file) parser.

Extracts headers, load commands, sections, symbols, and imports from
Mach-O binaries — without external dependencies.
"""

from __future__ import annotations

import logging
import math
import struct
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


# Mach-O magic constants
MACHO_MAGICS = {
    0xfeedface: ("MachO", "32-bit little-endian"),
    0xfeedfacf: ("MachO", "64-bit little-endian"),
    0xcefaedfe: ("MachO", "32-bit big-endian"),
    0xcffaedfe: ("MachO", "64-bit big-endian"),
}

# CPU types
CPU_TYPES = {
    0x7: "x86 (i386)",
    0x8: "x86_64",
    0xc: "ARM",
    0x100000c: "AArch64 (ARM64)",
}

# Load command types
LC_TYPES = {
    1: "LC_SEGMENT (32-bit segment)",
    2: "LC_SYMTAB",
    3: "LC_SYMSEG",
    5: "LC_ID_DYLIB (library path)",
    6: "LC_LOAD_DYLINKER (dynamic linker)",
    8: "LC_ID_UNIXTHREAD (main thread)",
    9: "LC_MAIN (entry point replacement)",
    12: "LC_CODE_SIGNATURE",
    13: "LC_SEGMENT_64 (64-bit segment)",
    15: "LC_ROUTINES_64",
    17: "LC_SOURCE_VERSION",
    18: "LC_DYLIB_CODE_SIGN_DRS",
    19: "LC_LINKER_OPTIMIZATION_HINT",
    20: "LC_DSYMTAB",
    22: "LC_LOAD_DYLIB (dependency)",
    23: "LC_ID_DYLINKER (dynamic linker ID)",
    24: "LC_PREPAGE",
    25: "LC_DYLD_INFO_ONLY",
    26: "LC_DYLD_INFO_ONLY_ENCRYPTED",
    27: "LC_LOAD_UPWARD_DYLIB",
    28: "LC_RPATH (runtime path)",
    29: "LC_CODE_SIGNATURE",
    30: "LC_SEGMENT_SPLIT_INFO",
    31: "LC_REEXPORT_DYLIB",
    33: "LC_LAZY_LOAD_DYLIB",
    34: "LC_ENCRYPTION_INFO",
    35: "LC_ENCRYPTION_INFO_64",
    37: "LC_DYLD_EXPORTS_TRIE",
    38: "LC_DYLD_CHAINED_FIXUPS",
}

# Section flags
SECTION_FLAGS = {
    0x0: "PURE_CODE",
    0x1: "PURGED_CODES",
    0x2: "SYMBOL_STUBS",
    0x3: "MOD_INIT_FUNC_ADDRS (Mach-O 4+)",
    0x4: "MOD_TERM_FUNC_ADDRS (Mach-O 4+)",
    0x5: "COALESCED",
    0x6: "ZERO_FILL",
    0x7: "IGNORED_CLIFC",
    0x8: "SOME_INSTRUCTIONS",
    0x9: "EXT_RELOC (Mach-O 3)",
    0xa: "LOCAL_RELOC (Mach-O 3)",
}


@dataclass
class MachOLoadCommand:
    """A parsed load command."""
    cmd: int
    cmdsize: int
    name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": LC_TYPES.get(self.cmd, f"UNKNOWN({self.cmd})"),
            "cmd": hex(self.cmd),
            "size": self.cmdsize,
            "name": self.name or None,
        }


class MachOAnalyzer:
    """Parse Mach-O binaries and extract structured metadata."""

    def __init__(self):
        self._data = b""
        self._magic = 0
        self._is_64bit = False
        self._is_big_endian = False
        self._cpu_type = 0
        self._cpu_subtype = 0
        self._file_type = 0
        self._ncmds = 0
        self._sizeofcmds = 0
        self._flags = 0

    def analyze(self, path: str) -> Dict[str, Any]:
        """Analyze a Mach-O file and return structured metadata.

        Args:
            path: Path to the Mach-O file.

        Returns:
            Dictionary with comprehensive Mach-O analysis results.
        """
        try:
            with open(path, "rb") as f:
                self._data = f.read()
        except (OSError, IOError) as e:
            return {"error": str(e)}

        result = {
            "format": "Mach-O",
            "is_64bit": self._is_64bit,
            "is_big_endian": self._is_big_endian,
            "cpu_type": None,
            "file_type": None,
            "load_commands": [],
            "sections": [],
            "imports": [],
            "exports": [],
            "dependencies": [],
        }

        if not self._parse_header():
            result["error"] = "Failed to parse Mach-O header"
            return result

        result["is_64bit"] = self._is_64bit
        result["is_big_endian"] = self._is_big_endian
        result["cpu_type"] = CPU_TYPES.get(self._cpu_type, f"UNKNOWN({self._cpu_type})")
        result["file_type"] = self._get_file_type_name()

        # Parse load commands to find sections and dependencies
        result["load_commands"], result["dependencies"] = self._parse_load_commands()

        return result

    def _parse_header(self) -> bool:
        """Parse Mach-O universal/mach header."""
        if len(self._data) < 28:
            # Could be a fat (universal) binary — check for fat magic
            if len(self._data) >= 4 and self._data[:4] in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                return self._parse_fat_header()

            # Could be a thin Mach-O header — check magic as big-endian (standard format)
            if len(self._data) >= 4:
                magic_be = struct.unpack_from(">I", self._data, 0)[0]
                if magic_be in MACHO_MAGICS:
                    return True
            return False

        # Check big-endian magic first (standard Mach-O format)
        magic_be = struct.unpack_from(">I", self._data, 0)[0]
        if magic_be in MACHO_MAGICS:
            self._magic = magic_be
            is_64 = (magic_be == 0xfeedfacf or magic_be == 0xcffaedfe)
            self._is_64bit = is_64
            self._detect_cpu_type()
            return True

        # Also try little-endian interpretation (some tools write LE)
        magic_le = struct.unpack_from("<I", self._data, 0)[0]
        if magic_le in MACHO_MAGICS:
            self._magic = magic_le
            is_64 = (magic_le == 0xfeedfacf or magic_le == 0xcffaedfe)
            self._is_64bit = is_64
            self._detect_cpu_type()
            return True

        return False

    def _detect_cpu_type(self) -> None:
        """Read cputype/cpusubtype from the thin header.

        The magic alone cannot settle endianness: MH_CIGAM is the byte swap of
        MH_MAGIC, so both readings are "valid". Try little-endian first, then
        big-endian, and accept the reading that names a known CPU type.
        """
        for endian in ("<", ">"):
            try:
                cputype = struct.unpack_from(endian + "I", self._data, 4)[0]
                cpusubtype = struct.unpack_from(endian + "I", self._data, 8)[0]
            except struct.error:
                continue
            if cputype in CPU_TYPES:
                self._cpu_type = cputype
                self._cpu_subtype = cpusubtype
                self._is_big_endian = endian == ">"
                return

    def _parse_fat_header(self) -> bool:
        """Parse a Universal (fat) binary header."""
        magic = struct.unpack_from("<I", self._data, 0)[0]
        if magic not in (0xcafebabe, 0xbebafeca):
            return False

        nfat_arch = struct.unpack_from(">I", self._data, 4)[0]

        # Read each architecture's Mach-O header to find the first valid one
        offset = 20  # Fat header size
        for i in range(min(nfat_arch, 16)):
            if offset + 20 > len(self._data):
                break

            cputype = struct.unpack_from(">I", self._data, offset)[0]
            cpusubtype = struct.unpack_from(">I", self._data, offset + 4)[0]
            off = struct.unpack_from(">I", self._data, offset + 8)[0]
            size = struct.unpack_from(">I", self._data, offset + 12)[0]

            if off + 28 > len(self._data):
                break

            # Check if this architecture contains a valid Mach-O header
            arch_magic = struct.unpack_from("<I", self._data, off)[0]
            if arch_magic in MACHO_MAGICS:
                # Found a valid Mach-O within the fat binary
                self._magic = arch_magic
                self._cpu_type = cputype
                self._is_64bit = (arch_magic in (0xfeedfacf, 0xcffaedfe))
                self._is_big_endian = False  # Fat binaries on macOS are little-endian
                return True

            offset += 20  # fat_arch size

        return False

    def _get_file_type_name(self) -> Optional[str]:
        """Get a human-readable file type name."""
        if not self._magic:
            magic_val = struct.unpack_from("<I", self._data, 0)[0] if len(self._data) >= 4 else 0
        else:
            magic_val = self._magic

        is_64 = (magic_val in (0xfeedfacf, 0xcffaedfe))
        endian = ">" if ((self._is_big_endian and not is_64) or (magic_val in (0xcefaedfe, 0xcffaedfe))) else "<"

        type_offset = 12 if self._is_64bit else 8
        if len(self._data) >= type_offset + 2:
            ftype = struct.unpack_from(f"{endian}I", self._data, type_offset)[0]
            type_names = {
                1: "MH_OBJECT (relocatable object)",
                2: "MH_EXECUTE (executable)",
                3: "MH_FVMLIB (fixed VM library)",
                4: "MH_CORE (core dump)",
                5: "MH_PRELOAD (preloaded executable)",
                6: "MH_DYLIB (dynamic library)",
                7: "MH_DYLINKER (dynamic linker)",
                8: "MH_BUNDLE (bundle)",
                9: "MH_DYLIB_STUB (stub library)",
                10: "MH_DSYM (debug info companion)",
            }
            return type_names.get(ftype, f"UNKNOWN({ftype})")

        return None

    def _parse_load_commands(self) -> tuple[List[Dict[str, Any]], List[str]]:
        """Parse Mach-O load commands."""
        if not self._magic or len(self._data) < 28:
            return [], []

        # Determine endianness and offsets
        is_le = (self._magic in (0xfeedface, 0xfeedfacf))
        endian = "<" if is_le else ">"

        # Load command offset after header
        hdr_size = 28 if self._is_64bit else 28
        cmd_offset = hdr_size

        load_commands = []
        dependencies = []
        sections_data = {}  # name -> list of section info

        for _ in range(min(self._ncmds, 256)):
            if cmd_offset + 8 > len(self._data):
                break

            cmd = struct.unpack_from(f"{endian}I", self._data, cmd_offset)[0]
            cmdsize = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 4)[0]

            if cmdsize < 8 or cmd_offset + cmdsize > len(self._data):
                break

            lc = MachOLoadCommand(cmd=cmd, cmdsize=cmdsize)
            lc_data = {}

            # Parse command-specific data
            if cmd == 2:  # LC_SYMTAB
                lc_data["symoff"] = hex(struct.unpack_from(f"{endian}I", self._data, cmd_offset + 8)[0])
                lc_data["nsyms"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 12)[0]
                lc_data["stroff"] = hex(struct.unpack_from(f"{endian}I", self._data, cmd_offset + 16)[0])
                lc_data["strsize"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 20)[0]

            elif cmd == 1:  # LC_SEGMENT (32-bit)
                seg_name_bytes = self._data[cmd_offset+8:cmd_offset+16]
                lc.name = seg_name_bytes.rstrip(b"\x00").decode("ascii", errors="replace") or ""
                lc_data["vmaddr"] = hex(struct.unpack_from(f"{endian}I", self._data, cmd_offset + 16)[0])
                lc_data["vmsize"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 20)[0]
                lc_data["fileoff"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 24)[0]
                lc_data["filesize"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 28)[0]

            elif cmd == 13:  # LC_SEGMENT_64 (64-bit)
                seg_name_bytes = self._data[cmd_offset+8:cmd_offset+16]
                lc.name = seg_name_bytes.rstrip(b"\x00").decode("ascii", errors="replace") or ""
                lc_data["vmaddr"] = hex(struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 16)[0])
                lc_data["vmsize"] = struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 24)[0]
                lc_data["fileoff"] = struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 32)[0]
                lc_data["filesize"] = struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 40)[0]

            elif cmd == 22:  # LC_LOAD_DYLIB (dependency)
                str_off = cmd_offset + 16
                if str_off < len(self._data):
                    end = self._data.find(b"\x00", str_off)
                    dep_name = self._data[str_off:end].decode("ascii", errors="replace") if end > str_off else ""
                    dependencies.append(dep_name)
                    lc.name = dep_name

            elif cmd == 5:  # LC_ID_DYLIB (library name)
                str_off = cmd_offset + 16
                if str_off < len(self._data):
                    end = self._data.find(b"\x00", str_off)
                    lib_name = self._data[str_off:end].decode("ascii", errors="replace") if end > str_off else ""
                    lc.name = lib_name

            elif cmd == 9:  # LC_MAIN (entry point for PIE executables)
                entryoff = struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 8)[0]
                stacksize = struct.unpack_from(f"{endian}Q", self._data, cmd_offset + 16)[0]
                lc_data["entryoff"] = hex(entryoff)
                lc_data["stacksize"] = stacksize

            elif cmd == 8:  # LC_UNIXTHREAD (main thread for non-PIE)
                lc_data["note"] = "Contains entry point and initial register state"

            elif cmd == 25:  # LC_DYLD_INFO_ONLY
                lc_data["reloc_off"] = hex(struct.unpack_from(f"{endian}I", self._data, cmd_offset + 8)[0])
                lc_data["reloc_size"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 12)[0]
                lc_data["symoff"] = hex(struct.unpack_from(f"{endian}I", self._data, cmd_offset + 16)[0])
                lc_data["nsyms"] = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 20)[0]

            elif cmd == 34:  # LC_ENCRYPTION_INFO
                crypt_off = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 8)[0]
                crypt_size = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 12)[0]
                crypt_id = struct.unpack_from(f"{endian}I", self._data, cmd_offset + 16)[0]
                lc_data["crypt_off"] = hex(crypt_off)
                lc_data["crypt_size"] = crypt_size
                lc_data["crypt_id"] = crypt_id

            load_commands.append({
                "cmd": lc.to_dict(),
                "details": lc_data,
            })

            cmd_offset += cmdsize

        return load_commands, dependencies


# ── WebAssembly detection helper ───────────────────────────────────────

def detect_webassembly(data: bytes) -> bool:
    """Check if data represents a WebAssembly binary."""
    if len(data) < 8:
        return False
    # WASM magic + version header: \0asm\x01\x00\x00\x00
    wasm_magic = b"\x00\x61\x73\x6d"  # \0asm
    wasm_version = b"\x01\x00\x00\x00"
    return data[:4] == wasm_magic and data[4:8] == wasm_version


def analyze_webassembly(path: str) -> Dict[str, Any]:
    """Analyze a WebAssembly binary for metadata."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        return {"error": "Cannot read file"}

    if not detect_webassembly(data):
        return {"error": "Not a WebAssembly binary", "format": "WebAssembly (not detected)"}

    result = {
        "format": "WebAssembly",
        "magic": data[:4].hex(),
        "version": struct.unpack_from("<I", data, 4)[0] if len(data) >= 8 else None,
        "file_size": len(data),
        "sections": [],
    }

    # Parse WASM sections after header
    offset = 8
    while offset < len(data):
        section_id = data[offset]
        size_data = data[offset+1:offset+4]
        if len(size_data) < 3:
            break

        import math as _math
        # LEB128 encoding for section size
        sec_size = 0
        shift = 0
        pos = offset + 1
        while pos < len(data) and data[pos] & 0x80:
            sec_size |= (data[pos] & 0x7F) << shift
            shift += 7
            pos += 1
        if pos < len(data):
            sec_size |= data[pos] << shift
            pos += 1

        section_names = {
            0: "CUSTOM",
            1: "TYPE",
            2: "IMPORT",
            3: "FUNCTION",
            4: "TABLE",
            5: "MEMORY",
            6: "GLOBAL",
            7: "EXPORT",
            8: "START",
            9: "ELEMENT",
            10: "CODE",
            11: "DATA",
        }

        result["sections"].append({
            "id": section_id,
            "name": section_names.get(section_id, f"UNKNOWN({section_id})"),
            "size": sec_size,
        })

        offset = pos + sec_size

    return result
