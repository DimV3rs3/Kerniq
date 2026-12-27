"""ELF (Executable and Linkable Format) file parser.

Extracts detailed information from Linux/Unix ELF files including headers,
sections, segments, imports (PLT/GOT), exports (dynsym), and symbols —
without external dependencies.
"""

from __future__ import annotations

import logging
import math
import struct
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


logger = logging.getLogger(__name__)


@dataclass
class ELFImport:
    """An imported function from an ELF file."""
    name: str
    library: str
    ordinal: int = 0
    is_ordinal: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name if not self.is_ordinal else f"ord#{self.ordinal}",
            "library": self.library,
            "ordinal": self.ordinal,
            "is_ordinal": self.is_ordinal,
        }


@dataclass
class ELFExport:
    """An exported symbol from an ELF file."""
    name: str
    value: int = 0
    size: int = 0
    library: str = ""
    section_index: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name if self.name else f"ord#{self.value}",
            "value": hex(self.value),
            "size": self.size,
            "library": self.library or None,
            "section_index": self.section_index,
        }


# ELF type constants
ELF_TYPES = {
    0: "ET_NONE",
    1: "ET_REL (relocatable)",
    2: "ET_EXEC (executable)",
    3: "ET_DYN (shared object)",
    4: "ET_CORE (core dump)",
}

# ELF machine types
ELF_MACHINE_NAMES = {
    0x00: "None",
    0x02: "SPARC",
    0x03: "x86",
    0x08: "MIPS",
    0x14: "PowerPC",
    0x15: "PowerPC64",
    0x16: "Alpha",
    0x28: "ARM",
    0x2B: "SuperH",
    0x32: "IA-64",
    0x3E: "x86-64",
    0x57: "AMD64",
    0x90: "MIPS",
    0xB7: "AArch64",
    0xF3: "RISC-V",
}

# ELF section types
SHT_NAMES = {
    0: "SHT_NULL (unused)",
    1: "SHT_PROGBITS",
    2: "SHT_SYMTAB",
    3: "SHT_STRTAB",
    4: "SHT_RELA",
    5: "SHT_HASH",
    6: "SHT_DYNAMIC",
    7: "SHT_NOTE",
    8: "SHT_NOBITS",
    9: "SHT_REL",
    10: "SHT_SHLIB",
    11: "SHT_DYNSYM",
    14: "SHT_INIT_ARRAY",
    15: "SHT_FINI_ARRAY",
    16: "SHT_PREINIT_ARRAY",
    17: "SHT_GROUP",
    18: "SHT_SYMTAB_SHNDX",
}

# ELF segment types
PT_NAMES = {
    0: "NULL",
    1: "LOAD (loadable segment)",
    2: "DYNAMIC (dynamic linking info)",
    3: "INTERP (interpreter path)",
    4: "NOTE",
    5: "SHLIB",
    6: "PHDR (program header table)",
    7: "TLS (thread-local storage)",
    0x6474e550: "GNU_EH_FRAME",
    0x6474e551: "GNU_STACK",
    0x6474e552: "GNU_RELRO",
}

# ELF symbol binding
STB_NAMES = {
    0: "LOCAL",
    1: "GLOBAL",
    2: "WEAK",
}

# ELF symbol types
STT_NAMES = {
    0: "NOTYPE",
    1: "OBJECT (data)",
    2: "FUNC (function)",
    3: "SECTION",
    4: "FILE",
    8: "COMMON",
}


class ELFAnalyzer:
    """Parse ELF files and extract structured metadata."""

    def __init__(self):
        self._data = b""
        self._ei_class = 0      # 1=32-bit, 2=64-bit
        self._ei_data = 0       # 1=little-endian, 2=big-endian
        self._e_type = 0
        self._e_machine = 0
        self._e_version = 0
        self._e_entry = 0
        self._e_phoff = 0
        self._e_shoff = 0
        self._e_flags = 0
        self._e_ehsize = 0
        self._e_phentsize = 0
        self._e_phnum = 0
        self._e_shentsize = 0
        self._e_shnum = 0
        self._e_shstrndx = 0

    def analyze(self, path: str) -> Dict[str, Any]:
        """Analyze an ELF file and return structured metadata.

        Args:
            path: Path to the ELF file.

        Returns:
            Dictionary with comprehensive ELF analysis results.
        """
        try:
            with open(path, "rb") as f:
                self._data = f.read()
        except (OSError, IOError) as e:
            return {"error": str(e)}

        result = {
            "format": "ELF",
            "is_32bit": False,
            "is_64bit": False,
            "type": ELF_TYPES.get(self._e_type, f"UNKNOWN({self._e_type})"),
            "machine": ELF_MACHINE_NAMES.get(self._e_machine, f"UNKNOWN({self._e_machine})"),
            "sections": [],
            "segments": [],
            "imports": [],
            "exports": [],
            "dynamic_entries": [],
            "debug_info": None,
        }

        if not self._parse_elf_header():
            result["error"] = "Failed to parse ELF header"
            return result

        result["is_32bit"] = (self._ei_class == 1)
        result["is_64bit"] = (self._ei_class == 2)
        result["entry_point"] = hex(self._e_entry) if self._e_entry else None
        result["type_str"] = ELF_TYPES.get(self._e_type, f"UNKNOWN({self._e_type})")
        result["machine_str"] = ELF_MACHINE_NAMES.get(self._e_machine, f"UNKNOWN({self._e_machine})")
        # The result dict was built before _parse_elf_header() ran, so the
        # early "type"/"machine" entries still hold the zero defaults.
        result["type"] = result["type_str"]
        result["machine"] = result["machine_str"]

        # Parse section headers (needed for symbol/strtab lookups)
        sections = self._parse_section_headers()
        result["sections"] = sections

        # Parse program headers (segments)
        segments = self._parse_program_headers(sections)
        result["segments"] = segments

        # Extract symbols from section info first (for function discovery)
        all_symbols = []
        for sec in sections:
            if "symbols" in sec:
                all_symbols.extend(sec["symbols"])
        result["_internal_symbols"] = all_symbols  # Used internally by tools

        # Parse dynamic imports and exports
        dyn_info = self._parse_dynamic_section(sections)
        result["dynamic_entries"] = dyn_info.get("entries", [])
        result["imports"] = dyn_info.get("imports", [])[:100]  # Limit for LLM
        result["exports"] = dyn_info.get("exports", [])[:100]   # Limit for LLM

        # Look for debug info in section headers
        result["debug_info"] = self._find_debug_info(sections)

        return result

    def _parse_elf_header(self) -> bool:
        """Parse ELF file header (e_ident + ElfN_Ehdr)."""
        if len(self._data) < 52:
            # Check minimum size for ELF identification
            if len(self._data) >= 4 and self._data[:4] == b"\x7fELF":
                return True  # At least we have the magic
            return False

        # e_ident: Magic + class + data + version + OS/ABI
        if self._data[:4] != b"\x7fELF":
            return False

        self._ei_class = self._data[4]   # 1=32-bit, 2=64-bit
        self._ei_data = self._data[5]    # 1=little-endian, 2=big-endian

        if self._ei_class not in (1, 2):
            return False

        is_le = (self._ei_data == 1)
        endian = "<" if is_le else ">"

        if self._ei_class == 2:
            # ELF64 header
            try:
                self._e_type = struct.unpack_from(f"{endian}H", self._data, 16)[0]
                self._e_machine = struct.unpack_from(f"{endian}H", self._data, 18)[0]
                self._e_version = struct.unpack_from(f"{endian}I", self._data, 20)[0]
                self._e_entry = struct.unpack_from(f"{endian}Q", self._data, 24)[0]
                self._e_phoff = struct.unpack_from(f"{endian}Q", self._data, 32)[0]
                self._e_shoff = struct.unpack_from(f"{endian}Q", self._data, 40)[0]
                self._e_flags = struct.unpack_from(f"{endian}I", self._data, 48)[0]
                self._e_ehsize = struct.unpack_from(f"{endian}H", self._data, 50)[0]
                self._e_phentsize = struct.unpack_from(f"{endian}H", self._data, 52)[0]
                self._e_phnum = struct.unpack_from(f"{endian}H", self._data, 54)[0]
                self._e_shentsize = struct.unpack_from(f"{endian}H", self._data, 56)[0]
                self._e_shnum = struct.unpack_from(f"{endian}H", self._data, 58)[0]
                self._e_shstrndx = struct.unpack_from(f"{endian}H", self._data, 60)[0]
                return True
            except (struct.error, IndexError):
                pass

        elif self._ei_class == 1:
            # ELF32 header
            try:
                self._e_type = struct.unpack_from(f"{endian}H", self._data, 16)[0]
                self._e_machine = struct.unpack_from(f"{endian}H", self._data, 18)[0]
                self._e_version = struct.unpack_from(f"{endian}I", self._data, 20)[0]
                self._e_entry = struct.unpack_from(f"{endian}I", self._data, 24)[0]
                self._e_phoff = struct.unpack_from(f"{endian}I", self._data, 28)[0]
                self._e_shoff = struct.unpack_from(f"{endian}I", self._data, 32)[0]
                self._e_flags = struct.unpack_from(f"{endian}I", self._data, 36)[0]
                self._e_ehsize = struct.unpack_from(f"{endian}H", self._data, 40)[0]
                self._e_phentsize = struct.unpack_from(f"{endian}H", self._data, 42)[0]
                self._e_phnum = struct.unpack_from(f"{endian}H", self._data, 44)[0]
                self._e_shentsize = struct.unpack_from(f"{endian}H", self._data, 46)[0]
                self._e_shnum = struct.unpack_from(f"{endian}H", self._data, 48)[0]
                self._e_shstrndx = struct.unpack_from(f"{endian}H", self._data, 50)[0]
                return True
            except (struct.error, IndexError):
                pass

        return False

    def _parse_section_headers(self) -> List[Dict[str, Any]]:
        """Parse ELF section headers and extract associated data."""
        sections = []

        if not self._e_shoff or not self._e_shnum or not self._e_shentsize:
            return sections

        # First pass: read all section headers
        sec_headers = []
        for i in range(self._e_shnum):
            off = self._e_shoff + i * max(self._e_shentsize, 64)
            if off + (64 if self._ei_class == 2 else 40) > len(self._data):
                break

            is_le = (self._ei_data == 1)
            endian = "<" if is_le else ">"

            sh_name_idx = struct.unpack_from(f"{endian}I", self._data, off)[0]
            sh_type = struct.unpack_from(f"{endian}I", self._data, off + 4)[0]
            if self._ei_class == 2:
                sh_flags = struct.unpack_from(f"{endian}Q", self._data, off + 8)[0]
                sh_addr = struct.unpack_from(f"{endian}Q", self._data, off + 16)[0]
                sh_offset = struct.unpack_from(f"{endian}Q", self._data, off + 24)[0]
                sh_size = struct.unpack_from(f"{endian}Q", self._data, off + 32)[0]
            else:
                sh_flags = struct.unpack_from(f"{endian}I", self._data, off + 8)[0]
                sh_addr = struct.unpack_from(f"{endian}I", self._data, off + 12)[0]
                sh_offset = struct.unpack_from(f"{endian}I", self._data, off + 16)[0]
                sh_size = struct.unpack_from(f"{endian}I", self._data, off + 20)[0]

            if self._ei_class == 2:
                link = struct.unpack_from(f"{endian}I", self._data, off + 40)[0]
                info = struct.unpack_from(f"{endian}I", self._data, off + 44)[0]
                addralign = struct.unpack_from(f"{endian}Q", self._data, off + 56)[0]
                entsize = struct.unpack_from(f"{endian}Q", self._data, off + 58)[0]
            else:
                link = struct.unpack_from(f"{endian}I", self._data, off + 24)[0]
                info = struct.unpack_from(f"{endian}I", self._data, off + 28)[0]
                addralign = struct.unpack_from(f"{endian}I", self._data, off + 32)[0]
                entsize = struct.unpack_from(f"{endian}I", self._data, off + 36)[0]

            sec_headers.append({
                "index": i,
                "name_idx": sh_name_idx,
                "type": sh_type,
                "flags": sh_flags,
                "addr": sh_addr,
                "offset": sh_offset,
                "size": sh_size,
                "link": link,
                "info": info,
                "addralign": addralign,
                "entsize": entsize,
            })

        # Get section name string table data
        strtab_data = b""
        if self._e_shstrndx < len(sec_headers):
            sh_strsec = sec_headers[self._e_shstrndx]
            str_off = sh_strsec["offset"]
            str_sz = sh_strsec["size"]
            if str_off + str_sz <= len(self._data):
                raw_strtab = self._data[str_off:str_off + str_sz]
                null_pos = raw_strtab.find(b"\x00")
                if null_pos > 0:
                    strtab_data = raw_strtab[:null_pos]

        # Get names and build section list
        for hdr in sec_headers:
            name = f".section{hdr['index']}"
            if strtab_data and hdr["name_idx"] < len(strtab_data):
                end = strtab_data.find(b"\x00", hdr["name_idx"])
                if end > hdr["name_idx"]:
                    name = strtab_data[hdr["name_idx"]:end].decode("ascii", errors="replace")

            section = {
                "index": hdr["index"],
                "name": name,
                "type": SHT_NAMES.get(hdr["type"], f"UNKNOWN({hdr['type']})"),
                "flags": hdr["flags"],
                "virtual_address": hex(hdr["addr"]),
                "offset": hex(hdr["offset"]),
                "size": hdr["size"],
                "entropy": 0.0,
            }

            # Calculate entropy for content sections
            if hdr["type"] in (1,) and hdr["size"] > 16:  # SHT_PROGBITS
                if hdr["offset"] + min(hdr["size"], 8192) <= len(self._data):
                    sec_data = self._data[hdr["offset"]:hdr["offset"] + min(hdr["size"], 8192)]
                    section["entropy"] = round(self._calculate_entropy(sec_data), 4)

            sections.append(section)

        # Second pass: extract symbols from SYMTAB and DYNSYM sections
        for hdr in sec_headers:
            if hdr["type"] not in (2, 11):  # SHT_SYMTAB or SHT_DYNSYM
                continue

            strtab_idx = hdr["link"]
            if strtab_idx >= len(sec_headers):
                continue

            strtab_hdr = sec_headers[strtab_idx]
            if strtab_hdr["offset"] + strtab_hdr["size"] > len(self._data):
                continue

            strtab_data_raw = self._data[strtab_hdr["offset"]:strtab_hdr["offset"] + strtab_hdr["size"]]

            # Parse symbols
            num_syms = hdr["size"] // max(hdr["entsize"], 16) if self._ei_class == 2 else hdr["size"] // max(hdr["entsize"], 8)
            symbols = []
            for s in range(min(num_syms, 5000)):
                sym_off = hdr["offset"] + s * max(hdr["entsize"], 16 if self._ei_class == 2 else 16)
                if sym_off + (24 if self._ei_class == 2 else 16) > len(self._data):
                    break

                is_le = (self._ei_data == 1)
                endian = "<" if is_le else ">"

                if self._ei_class == 2:
                    st_name = struct.unpack_from(f"{endian}I", self._data, sym_off)[0]
                    st_info = self._data[sym_off + 4]
                    st_other = self._data[sym_off + 5]
                    st_shndx = struct.unpack_from(f"{endian}H", self._data, sym_off + 6)[0]
                    st_value = struct.unpack_from(f"{endian}Q", self._data, sym_off + 8)[0]
                    st_size = struct.unpack_from(f"{endian}Q", self._data, sym_off + 16)[0]
                else:
                    st_name = struct.unpack_from(f"{endian}I", self._data, sym_off)[0]
                    st_value = struct.unpack_from(f"{endian}I", self._data, sym_off + 4)[0]
                    st_size = struct.unpack_from(f"{endian}I", self._data, sym_off + 8)[0]
                    st_info = self._data[sym_off + 12]
                    st_other = self._data[sym_off + 13]
                    st_shndx = struct.unpack_from(f"{endian}H", self._data, sym_off + 14)[0]

                # Extract symbol name from string table
                sym_name = ""
                if st_name < len(strtab_data_raw):
                    end = strtab_data_raw.find(b"\x00", st_name)
                    if end > st_name:
                        sym_name = strtab_data_raw[st_name:end].decode("ascii", errors="replace")

                symbol_type = (st_info & 0xF)
                symbol_bind = (st_info >> 4) & 0x3

                symbols.append({
                    "name": sym_name,
                    "value": st_value,
                    "size": st_size,
                    "type": STT_NAMES.get(symbol_type, f"UNKNOWN({symbol_type})"),
                    "binding": STB_NAMES.get(symbol_bind, f"UNKNOWN({symbol_bind})"),
                    "section_index": st_shndx,
                    "is_global": symbol_bind == 1,
                })

            if symbols:
                for sec in sections:
                    if sec["index"] == hdr["index"]:
                        sec["symbol_count"] = len(symbols)
                        sec["_symbols"] = symbols
                        break

        return sections

    def _parse_program_headers(self, sections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Parse ELF program headers (segments)."""
        segments = []

        if not self._e_phoff or not self._e_phnum or not self._e_phentsize:
            return segments

        is_le = (self._ei_data == 1)
        endian = "<" if is_le else ">"

        for i in range(self._e_phnum):
            off = self._e_phoff + i * max(self._e_phentsize, 56)
            if off + (56 if self._ei_class == 2 else 32) > len(self._data):
                break

            if self._ei_class == 2:
                p_type = struct.unpack_from(f"{endian}I", self._data, off)[0]
                p_flags = struct.unpack_from(f"{endian}I", self._data, off + 4)[0]
                p_offset = struct.unpack_from(f"{endian}Q", self._data, off + 8)[0]
                p_vaddr = struct.unpack_from(f"{endian}Q", self._data, off + 16)[0]
                p_paddr = struct.unpack_from(f"{endian}Q", self._data, off + 24)[0]
                p_filesz = struct.unpack_from(f"{endian}Q", self._data, off + 32)[0]
                p_memsz = struct.unpack_from(f"{endian}Q", self._data, off + 40)[0]
                p_align = struct.unpack_from(f"{endian}Q", self._data, off + 48)[0]
            else:
                p_type = struct.unpack_from(f"{endian}I", self._data, off)[0]
                p_offset = struct.unpack_from(f"{endian}I", self._data, off + 4)[0]
                p_vaddr = struct.unpack_from(f"{endian}I", self._data, off + 8)[0]
                p_paddr = struct.unpack_from(f"{endian}I", self._data, off + 12)[0]
                p_filesz = struct.unpack_from(f"{endian}I", self._data, off + 16)[0]
                p_memsz = struct.unpack_from(f"{endian}I", self._data, off + 20)[0]
                p_flags = 4  # Default read for ELF32 (flags not available in standard)
                p_align = struct.unpack_from(f"{endian}I", self._data, off + 24)[0]

            perms = ""
            if p_type == 1:  # PT_LOAD
                if p_flags & 4:
                    perms += "r"
                else:
                    perms += "-"
                if p_flags & 2:
                    perms += "w"
                else:
                    perms += "-"
                if p_flags & 1:
                    perms += "x"
                else:
                    perms += "-"

            segment = {
                "index": i,
                "type": PT_NAMES.get(p_type, f"UNKNOWN({p_type})"),
                "flags": p_flags,
                "permissions": perms or "---",
                "virtual_address": hex(p_vaddr),
                "file_offset": hex(p_offset),
                "file_size": p_filesz,
                "memory_size": p_memsz,
            }

            # Calculate entropy for loadable segments with content
            if p_type == 1 and p_filesz > 16:
                end = min(p_offset + p_filesz, len(self._data))
                seg_data = self._data[p_offset:end]
                segment["entropy"] = round(self._calculate_entropy(seg_data), 4)

            segments.append(segment)

        return segments

    def _parse_dynamic_section(self, sections: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Parse the dynamic section (.dynamic) for imports and exports."""
        result = {
            "imports": [],
            "exports": [],
            "entries": [],
        }

        # Find .dynsym (symbol table for dynamic linking) and .dynstr (string table)
        dynsym_sec = None
        dynstr_sec = None
        plt_sec = None
        got_sec = None

        for sec in sections:
            name_lower = sec["name"].lower()
            if name_lower == ".dynsym":
                dynsym_sec = sec
            elif name_lower == ".dynstr":
                dynstr_sec = sec
            elif name_lower == ".plt" or name_lower == ".plt.sec":
                plt_sec = sec
            elif name_lower in (".got", ".got.plt"):
                got_sec = sec

        if not dynsym_sec or not dynstr_sec:
            return result

        # Read dynamic string table
        dynstr_off = int(dynstr_sec["offset"], 16) if isinstance(dynstr_sec["offset"], str) else dynstr_sec["offset"]
        dynstr_sz = dynstr_sec["size"]
        dynstr_data = self._data[dynstr_off:dynstr_off + dynstr_sz]

        # Find .dynamic section
        dyn_sec = None
        for sec in sections:
            if sec["name"].lower() == ".dynamic":
                dyn_sec = sec
                break

        if not dyn_sec:
            return result

        dyn_entries_data = self._read_section_data(dyn_sec)
        if not dyn_entries_data:
            return result

        # Parse DT entries
        entsize = max(dyn_sec.get("_entsize", 8 if self._ei_class == 2 else 8), 8)
        num_dyn = len(dyn_entries_data) // entsize

        dt_tags = {
            -1: "DT_NULL (end)",
            1: "DT_NEEDED (shared lib dep)",
            3: "DT_RELASZ",
            4: "DT_RELA",
            6: "DT_RELACOUNT",
            10: "DT_STRTAB (dynamic string table)",
            11: "DT_SYMTAB (dynamic symbol table)",
            12: "DT_STRSZ",
            13: "DT_PLTREL",
            14: "DT_RELASZ",
            17: "DT_JMPREL",
            20: "DT_BIND_NOW / DT_INIT_ARRAY",
            24: "DT_INIT",
            25: "DT_FINI",
            29: "DT_SONAME (shared object name)",
        }

        needed_libs = []
        soname = None

        for i in range(num_dyn):
            off = i * entsize
            if off + 8 > len(dyn_entries_data):
                break

            is_le = (self._ei_data == 1)
            endian = "<" if is_le else ">"

            tag_bytes = dyn_entries_data[off:min(off + 4, len(dyn_entries_data))]
            if len(tag_bytes) < 4:
                break

            d_tag = struct.unpack_from(f"{endian}I", tag_bytes)[0]

            val_bytes = dyn_entries_data[off+4:min(off+entsize, len(dyn_entries_data))]
            d_val = struct.unpack_from(f"{endian}I", val_bytes)[0] if len(val_bytes) >= 4 else 0

            tag_name = dt_tags.get(-d_tag, f"DT_{d_tag}")

            result["entries"].append({
                "tag": hex(d_tag),
                "name": tag_name,
                "value": hex(d_val),
            })

            if d_tag == -1:  # DT_NULL
                break
            elif d_tag == 1:  # DT_NEEDED
                str_off = dynstr_off + d_val
                if str_off < len(self._data):
                    end = self._data.find(b"\x00", str_off)
                    lib_name = self._data[str_off:end].decode("ascii", errors="replace") if end > str_off else ""
                    needed_libs.append(lib_name)
            elif d_tag == 29:  # DT_SONAME
                str_off = dynstr_off + d_val
                if str_off < len(self._data):
                    end = self._data.find(b"\x00", str_off)
                    soname = self._data[str_off:end].decode("ascii", errors="replace") if end > str_off else ""

        result["_needed_libs"] = needed_libs
        result["_soname"] = soname

        # Parse dynamic symbols for imports/exports
        dynsym_off = int(dynsym_sec["offset"], 16) if isinstance(dynsym_sec["offset"], str) else dynsym_sec["offset"]
        num_syms = min(dynsym_sec["size"] // max(entsize, 24), 5000)

        for i in range(num_syms):
            sym_off = dynsym_off + i * entsize
            if sym_off + (24 if self._ei_class == 2 else 16) > len(self._data):
                break

            is_le = (self._ei_data == 1)
            endian = "<" if is_le else ">"

            if self._ei_class == 2:
                st_name = struct.unpack_from(f"{endian}I", self._data, sym_off)[0]
                st_info = self._data[sym_off + 4]
                st_shndx = struct.unpack_from(f"{endian}H", self._data, sym_off + 6)[0]
                st_value = struct.unpack_from(f"{endian}Q", self._data, sym_off + 8)[0]
                st_size = struct.unpack_from(f"{endian}Q", self._data, sym_off + 16)[0]
            else:
                st_name = struct.unpack_from(f"{endian}I", self._data, sym_off)[0]
                st_value = struct.unpack_from(f"{endian}I", self._data, sym_off + 4)[0]
                st_size = struct.unpack_from(f"{endian}I", self._data, sym_off + 8)[0]
                st_info = self._data[sym_off + 12]
                st_shndx = struct.unpack_from(f"{endian}H", self._data, sym_off + 14)[0]

            symbol_type = (st_info & 0xF)
            symbol_bind = (st_info >> 4) & 0x3

            # Extract name from dynstr
            sym_name = ""
            if st_name < len(dynstr_data):
                end = dynstr_data.find(b"\x00", st_name)
                if end > st_name:
                    sym_name = dynstr_data[st_name:end].decode("ascii", errors="replace")

            if not sym_name or symbol_type == 0:
                continue

            is_export = (symbol_bind >= 1 and symbol_type == 2)
            is_import = (st_shndx in (0, 65281)) and symbol_type == 2

            sym_data = {
                "name": sym_name,
                "value": hex(st_value),
                "size": st_size,
                "type": STT_NAMES.get(symbol_type, f"UNKNOWN({symbol_type})"),
                "binding": STB_NAMES.get(symbol_bind, f"UNKNOWN({symbol_bind})"),
            }

            if is_export:
                result["exports"].append(sym_data)
            elif is_import:
                lib_name = needed_libs[0] if needed_libs else ""
                result["imports"].append(dict(sym_data, library=lib_name))

        return result

    def _find_debug_info(self, sections: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Look for debug information in section headers."""
        debug_sections = []

        for sec in sections:
            name_lower = sec["name"].lower()
            if ".debug" in name_lower or ".eh_frame" in name_lower or ".gcc_except_table" in name_lower:
                debug_sections.append({
                    "section": sec["name"],
                    "size": sec["size"],
                    "virtual_address": sec.get("virtual_address", ""),
                })

        if not debug_sections:
            return None

        total_size = sum(s["size"] for s in debug_sections)
        return {
            "has_debug_info": True,
            "sections": debug_sections[:20],
            "total_size": total_size,
        }

    def _read_section_data(self, sec: Dict[str, Any]) -> bytes:
        """Read raw data from a section."""
        offset_val = int(sec["offset"], 16) if isinstance(sec.get("offset"), str) else sec.get("offset", 0)
        size_val = sec.get("size", 0)

        if not isinstance(offset_val, int):
            return b""

        end = min(offset_val + size_val, len(self._data))
        start = max(offset_val, 0)
        return self._data[start:end]

    @staticmethod
    def _calculate_entropy(data: bytes) -> float:
        """Calculate Shannon entropy of data."""
        if not data:
            return 0.0

        freq = [0] * 256
        for b in data:
            freq[b] += 1

        length = len(data)
        entropy = 0.0
        for count in freq:
            if count == 0:
                continue
            p = count / length
            entropy -= p * math.log2(p)

        return entropy
