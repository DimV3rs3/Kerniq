"""PE (Portable Executable) file parser.

Extracts detailed information from Windows PE files including headers,
sections, imports, exports, and relocations — without external dependencies.
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


@dataclass
class PEImport:
    """An imported function or library from a PE file."""
    name: str
    ordinal: Optional[int] = None
    hint: int = 0
    is_ordinal: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name if not self.is_ordinal else f"#{self.ordinal}",
            "ordinal": self.ordinal,
            "hint": self.hint,
            "is_ordinal": self.is_ordinal,
        }


@dataclass
class PEExport:
    """An exported function or data item from a PE file."""
    name: str
    address: int = 0
    ordinal: int = 0
    forwarder: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name if self.name else f"ord#{self.ordinal}",
            "address": hex(self.address),
            "ordinal": self.ordinal,
            "forwarder": self.forwarder or None,
        }


class PEAnalyzer:
    """Parse Windows PE files and extract structured metadata."""

    # DLL character constants
    DLL_CHARACTERISTICS = {
        0x0001: "HIGH_ENTROPY_VA",
        0x0020: "DYNAMIC_BASE",
        0x0040: "FORCE_INTEGRITY",
        0x0080: "COOKIE",
        0x0100: "GUARD_CF",
        0x0200: "NX_COMPAT",
        0x0400: "NO_SEH",
        0x0800: "NO_BIND",
        0x1000: "APPCONTAINER",
        0x2000: "WDM_DRIVER",
        0x4000: "GUARD_CD",
        0x8000: "TERMINAL_SERVER_AWARE",
    }

    SECTION_CHARACTERISTICS = {
        0x20000000: "CONTENT_CODE",
        0x40000000: "CONTENT_INITIALIZED",
        0x80000000: "CONTENT_UNINITIALIZED",
    }

    SUBSYSTEM_NAMES = {
        0: "UNKNOWN",
        1: "NATIVE",
        2: "WINDOWS_GUI",
        3: "WINDOWS_CUI",
        5: "OS2_CUI",
        7: "POSIX_CUI",
        9: "WINDOWS_CE_GUI",
        10: "EFI_LIBRARY",
        11: "EFI_RUNTIME_DRIVER",
        12: "EFI_BOOT_SERVICE_DRIVER",
        13: "EFI_RUNTIME_SERVICE_DRIVER",
        14: "EFI_ROM",
        16: "XBOX",
        17: "WINDOWS_BOOT_APPLICATION",
    }

    OS_MAJOR_VERSIONS = {
        0: "Unknown",
        2: "Windows CE",
        4: "Windows NT/9x/2000/XP/Vista/7/8/10/11",
        64: "Windows Server 2003+",
    }

    def __init__(self):
        self._data = b""
        self._e_lfanew = 0
        self._machine = 0
        self._num_sections = 0
        self._timestamp = 0
        self._optional_magic = 0
        self._image_base = 0
        self._entry_point = 0
        self._section_alignment = 0
        self._file_alignment = 0
        self._os_version = (0, 0)
        self._subsystem = 0
        self._dll_characteristics = 0

    def analyze(self, path: str) -> Dict[str, Any]:
        """Analyze a PE file and return structured metadata.

        Args:
            path: Path to the PE file.

        Returns:
            Dictionary with comprehensive PE analysis results.
        """
        try:
            with open(path, "rb") as f:
                self._data = f.read()
        except (OSError, IOError) as e:
            return {"error": str(e)}

        result = {
            "format": "PE",
            "is_32bit": False,
            "is_64bit": False,
            "sections": [],
            "imports": {},
            "exports": [],
            "relocations": [],
            "debug_info": None,
        }

        # Parse PE headers
        if not self._parse_headers():
            result["error"] = "Failed to parse PE headers"
            return result

        result["is_32bit"] = (self._optional_magic == 0x10b)
        result["is_64bit"] = (self._optional_magic == 0x20b)
        result["machine"] = hex(self._machine)
        result["entry_point"] = hex(self._entry_point) if self._entry_point else None
        result["image_base"] = hex(self._image_base) if self._image_base else None
        result["subsystem"] = self.SUBSYSTEM_NAMES.get(self._subsystem, f"UNKNOWN({self._subsystem})")
        result["dll_characteristics"] = self._parse_dll_chars()

        # Parse sections
        result["sections"] = self._parse_sections()

        # Parse imports
        result["imports"] = self._parse_imports()

        # Parse exports
        result["exports"] = [e.to_dict() for e in self._parse_exports()]

        # Parse relocations
        result["relocations"] = self._parse_relocations()

        # Debug info
        result["debug_info"] = self._parse_debug_info()

        return result

    def _parse_headers(self) -> bool:
        """Parse PE file headers."""
        if len(self._data) < 64:
            return False

        # Check MZ header
        if self._data[:2] != b"MZ":
            return False

        try:
            # e_lfanew at offset 0x3C
            self._e_lfanew = struct.unpack_from("<I", self._data, 0x3C)[0]

            if self._e_lfanew + 4 > len(self._data):
                return False

            # Check PE signature
            pe_sig = self._data[self._e_lfanew:self._e_lfanew+4]
            if pe_sig != b"PE\x00\x00":
                return False

            # COFF header at e_lfanew + 4
            coff_offset = self._e_lfanew + 4
            self._machine = struct.unpack_from("<H", self._data, coff_offset)[0]
            self._num_sections = struct.unpack_from("<H", self._data, coff_offset + 2)[0]
            self._timestamp = struct.unpack_from("<I", self._data, coff_offset + 4)[0]

            # Optional header offset = COFF header size (offset 16-17) + COFF header start
            opt_hdr_size = struct.unpack_from("<H", self._data, coff_offset + 16)[0]
            self._opt_hdr_size = opt_hdr_size
            opt_start = self._e_lfanew + 24

            if opt_start + 2 > len(self._data):
                return False

            # Optional header magic
            self._optional_magic = struct.unpack_from("<H", self._data, opt_start)[0]

            if self._optional_magic == 0x10b:  # PE32
                self._image_base = struct.unpack_from("<I", self._data, opt_start + 16)[0]
                self._entry_point = struct.unpack_from("<I", self._data, opt_start + 20)[0]
                if opt_start + 32 <= len(self._data):
                    self._section_alignment = struct.unpack_from("<I", self._data, opt_start + 28)[0]
                    self._file_alignment = struct.unpack_from("<I", self._data, opt_start + 32)[0]
                # OS version at PE32 optional header offset 44-47 (MajorOSVersion=44, MinorOSVersion=45)
                if opt_start + 46 <= len(self._data):
                    maj = struct.unpack_from("<H", self._data, opt_start + 44)[0]
                    min_v = struct.unpack_from("<H", self._data, opt_start + 46)[0]
                    self._os_version = (maj, min_v)

            elif self._optional_magic == 0x20b:  # PE32+
                self._image_base = struct.unpack_from("<Q", self._data, opt_start + 16)[0]
                self._entry_point = struct.unpack_from("<I", self._data, opt_start + 20)[0]
                if opt_start + 32 <= len(self._data):
                    self._section_alignment = struct.unpack_from("<I", self._data, opt_start + 28)[0]
                    self._file_alignment = struct.unpack_from("<I", self._data, opt_start + 32)[0]
                # OS version at PE32+ offset 56-59 (MajorOSVersion=56, MinorOSVersion=58)
                if opt_start + 58 <= len(self._data):
                    maj = struct.unpack_from("<H", self._data, opt_start + 56)[0]
                    min_v = struct.unpack_from("<H", self._data, opt_start + 58)[0]
                    self._os_version = (maj, min_v)

            # Subsystem at PE32 offset 68-69, PE32+ offset 104-105
            sub_offset = opt_start + (104 if self._optional_magic == 0x20b else 68)
            if sub_offset + 2 <= len(self._data):
                self._subsystem = struct.unpack_from("<H", self._data, sub_offset)[0]

            # DLL characteristics at PE32 offset 70-71, PE32+ offset 106-107
            dll_offset = opt_start + (106 if self._optional_magic == 0x20b else 70)
            if dll_offset + 2 <= len(self._data):
                self._dll_characteristics = struct.unpack_from("<H", self._data, dll_offset)[0]

            return True

        except (struct.error, IndexError):
            return False

    def _parse_sections(self) -> List[Dict[str, Any]]:
        """Parse PE section headers."""
        if not self._e_lfanew or not self._num_sections:
            return []

        sections = []
        # SizeOfOptionalHeader lives in the COFF header (e_lfanew + 4 + 16),
        # not at e_lfanew + 24 + 16 — the old offset read a field of the
        # optional header and pushed the section table past the end of file.
        opt_hdr_size = getattr(self, "_opt_hdr_size", 0)
        if not opt_hdr_size:
            opt_hdr_size = struct.unpack_from("<H", self._data, self._e_lfanew + 20)[0]
        sec_offset = self._e_lfanew + 24 + opt_hdr_size

        for i in range(min(self._num_sections, 96)):
            if sec_offset + 40 > len(self._data):
                break

            try:
                name_bytes = self._data[sec_offset:sec_offset+8]
                name = name_bytes.rstrip(b"\x00").decode("ascii", errors="replace") or f".section{i}"

                virt_size = struct.unpack_from("<I", self._data, sec_offset + 8)[0]
                virt_addr = struct.unpack_from("<I", self._data, sec_offset + 12)[0]
                raw_sz = struct.unpack_from("<I", self._data, sec_offset + 16)[0]
                raw_off = struct.unpack_from("<I", self._data, sec_offset + 20)[0]
                relocations = struct.unpack_from("<H", self._data, sec_offset + 34)[0]

                # Get entropy
                entropy = 0.0
                if raw_sz > 16:
                    try:
                        with open("", "rb") as f:
                            pass
                    except Exception:
                        pass
                    import io
                    buf = io.BytesIO(self._data)
                    buf.seek(raw_off)
                    sec_data = buf.read(min(raw_sz, 8192))
                    if sec_data and len(sec_data) > 0:
                        entropy = self._calculate_entropy(sec_data)

                characteristics = struct.unpack_from("<I", self._data, sec_offset + 36)[0]
                char_strs = [name for bit, name in sorted(self.SECTION_CHARACTERISTICS.items())
                             if (characteristics & bit)]

                sections.append({
                    "name": name,
                    "virtual_address": hex(virt_addr),
                    "virtual_size": virt_size,
                    "raw_offset": hex(raw_off),
                    "raw_size": raw_sz,
                    "relocations": relocations,
                    "characteristics": characteristics,
                    "characteristic_names": char_strs,
                    "entropy": round(entropy, 4),
                })

            except (struct.error, IndexError):
                pass

            sec_offset += 40

        return sections

    def _parse_imports(self) -> Dict[str, List[Dict[str, Any]]]:
        """Parse PE import table."""
        imports: Dict[str, List[Dict[str, Any]]] = {}

        if self._optional_magic not in (0x10b, 0x20b):
            return imports

        # Get data directory offset for IMPORTS (index 1)
        dir_offset = self._e_lfanew + 24 + (self._optional_magic == 0x20b and 106 or 70)
        # Data entry size is 8 bytes each; imports at index 1
        data_dir_start = self._e_lfanew + 24 + (self._optional_magic == 0x20b and 106 or 70)

        try:
            if self._optional_magic == 0x10b:
                imp_rva = struct.unpack_from("<I", self._data, dir_offset + 1 * 8)[0]
                imp_size = struct.unpack_from("<I", self._data, dir_offset + 1 * 8 + 4)[0]
            else:
                imp_rva = struct.unpack_from("<I", self._data, dir_offset + 1 * 8)[0]
                imp_size = struct.unpack_from("<I", self._data, dir_offset + 1 * 8 + 4)[0]

            if not imp_rva or not imp_size:
                return imports

            # RVA to file offset conversion (simplified)
            import_rva = imp_rva
            while import_rva > 0:
                thunk_off = self._rva_to_offset(import_rva)
                if thunk_off is None or thunk_off + 20 > len(self._data):
                    break

                # OriginalFirstThunk at offset 0
                orig_ft = struct.unpack_from("<I", self._data, thunk_off)[0]
                if not orig_ft:
                    break

                name_rva = struct.unpack_from("<I", self._data, thunk_off + 12)[0]
                if name_rva == 0:
                    break

                # Read DLL name
                name_off = self._rva_to_offset(name_rva)
                if name_off is None or name_off > len(self._data):
                    break
                dll_name_end = self._data.find(b"\x00", name_off)
                dll_name = self._data[name_off:dll_name_end].decode("ascii", errors="replace") if dll_name_end > name_off else ""

                # Read import names from OriginalFirstThunk
                funcs: List[Dict[str, Any]] = []
                ft_offset = self._rva_to_offset(orig_ft)
                if ft_offset is None:
                    break

                while ft_offset < len(self._data):
                    hint_name_rva = struct.unpack_from("<I", self._data, ft_offset)[0]
                    if hint_name_rva == 0:
                        break

                    # Check if imported by ordinal (high bit set)
                    is_ordinal = False
                    ord_num = None
                    name_str = ""

                    if hint_name_rva & 0x80000000:
                        is_ordinal = True
                        ord_num = hint_name_rva & 0xFFFF
                    else:
                        hint_off = self._rva_to_offset(hint_name_rva)
                        if hint_off is not None and hint_off + 2 <= len(self._data):
                            name_off2 = hint_off + 2
                            name_end = self._data.find(b"\x00", name_off2)
                            if name_end > name_off2:
                                name_str = self._data[name_off2:name_end].decode("ascii", errors="replace")

                    funcs.append({
                        "name": name_str or f"ord#{ord_num}",
                        "ordinal": ord_num,
                        "is_ordinal": is_ordinal,
                        "hint": hint_name_rva & 0xFFFF if not is_ordinal else None,
                    })

                    ft_offset += 4

                imports[dll_name] = funcs
                import_rva += 20  # Size of IMAGE_IMPORT_DESCRIPTOR

        except (struct.error, IndexError):
            pass

        return imports

    def _parse_exports(self) -> List[PEExport]:
        """Parse PE export table."""
        exports: List[PEExport] = []

        if self._optional_magic not in (0x10b, 0x20b):
            return exports

        try:
            # Data directory for EXPORTS (index 0)
            data_dir_offset = self._e_lfanew + 24 + (self._optional_magic == 0x20b and 106 or 70)
            exp_rva = struct.unpack_from("<I", self._data, data_dir_offset)[0]
            exp_size = struct.unpack_from("<I", self._data, data_dir_offset + 4)[0]

            if not exp_rva or not exp_size:
                return exports

            exp_off = self._rva_to_offset(exp_rva)
            if exp_off is None or exp_off + 40 > len(self._data):
                return exports

            characteristics = struct.unpack_from("<I", self._data, exp_off)[0]
            timestamp = struct.unpack_from("<I", self._data, exp_off + 4)[0]
            major_ver = struct.unpack_from("<H", self._data, exp_off + 8)[0]
            minor_ver = struct.unpack_from("<H", self._data, exp_off + 10)[0]
            name_rva = struct.unpack_from("<I", self._data, exp_off + 12)[0]
            ordinal_base = struct.unpack_from("<I", self._data, exp_off + 16)[0]
            num_names = struct.unpack_from("<I", self._data, exp_off + 20)[0]
            num_ordinals = struct.unpack_from("<I", self._data, exp_off + 24)[0]

            # Read function names and addresses
            addr_table_rva = struct.unpack_from("<I", self._data, exp_off + 28)[0]
            name_ptr_table_rva = struct.unpack_from("<I", self._data, exp_off + 32)[0]
            ordinal_table_rva = struct.unpack_from("<I", self._data, exp_off + 36)[0]

            # Read DLL name
            dll_name = ""
            if name_rva:
                name_off = self._rva_to_offset(name_rva)
                if name_off is not None and name_off < len(self._data):
                    end = self._data.find(b"\x00", name_off)
                    dll_name = self._data[name_off:end].decode("ascii", errors="replace") if end > name_off else ""

            # Read export entries
            seen_names = set()
            for i in range(min(num_names, 10000)):
                if name_ptr_table_rva:
                    ptr_off = self._rva_to_offset(name_ptr_table_rva + i * 4)
                    if ptr_off is None or ptr_off + 4 > len(self._data):
                        break
                    name_rva_val = struct.unpack_from("<I", self._data, ptr_off)[0]
                    if name_rva_val == 0:
                        continue

                    name_off2 = self._rva_to_offset(name_rva_val)
                    if name_off2 is None or name_off2 + 1 > len(self._data):
                        continue
                    end = self._data.find(b"\x00", name_off2)
                    func_name = self._data[name_off2:end].decode("ascii", errors="replace") if end > name_off2 else ""

                    # Get address from address table
                    addr_rva_val = 0
                    if addr_table_rva:
                        addr_tbl_off = self._rva_to_offset(addr_table_rva + i * 4)
                        if addr_tbl_off is not None and addr_tbl_off + 4 <= len(self._data):
                            addr_rva_val = struct.unpack_from("<I", self._data, addr_tbl_off)[0]

                    # Get ordinal from ordinal table
                    ord_offset = self._rva_to_offset(ordinal_table_rva + i * 2) if ordinal_table_rva else None
                    ord_num = (struct.unpack_from("<H", self._data, ord_offset)[0] + ordinal_base
                              if ord_offset is not None and ord_offset + 2 <= len(self._data)
                              else ordinal_base + i)

                    # Check for forwarder reference
                    fwd_rva = addr_rva_val
                    fwd_off = self._rva_to_offset(fwd_rva) if fwd_rva else None
                    forwarder = ""
                    if fwd_off is not None and 0 < fwd_off < len(self._data):
                        end_fwd = self._data.find(b"\x00", fwd_off)
                        candidate = self._data[fwd_off:end_fwd].decode("ascii", errors="replace") if end_fwd > fwd_off else ""
                        # Forwarders contain a "." in the name (e.g., "KERNEL32.dll::FuncName")
                        if "." in candidate and len(candidate) > 5:
                            forwarder = candidate

                    export_name = func_name or f"ord#{ord_num}"
                    exports.append(PEExport(
                        name=export_name,
                        address=fwd_rva if fwd_rva else addr_rva_val,
                        ordinal=ord_num,
                        forwarder=forwarder,
                    ))

        except (struct.error, IndexError):
            pass

        return exports

    def _parse_relocations(self) -> List[Dict[str, Any]]:
        """Parse PE relocation table."""
        relocations = []

        if self._optional_magic not in (0x10b, 0x20b):
            return relocations

        try:
            data_dir_offset = self._e_lfanew + 24 + (self._optional_magic == 0x20b and 106 or 70)
            rel_rva = struct.unpack_from("<I", self._data, data_dir_offset + 8)[0]  # index 5
            rel_size = struct.unpack_from("<I", self._data, data_dir_offset + 12)[0]

            if not rel_rva or not rel_size:
                return relocations

            count = min(rel_size // 8, 1000)  # Limit relocation entries
            for i in range(count):
                block_off = self._rva_to_offset(rel_rva + i * 8)
                if block_off is None or block_off + 8 > len(self._data):
                    break

                block_size = struct.unpack_from("<I", self._data, block_off)[0]
                block_rva = struct.unpack_from("<I", self._data, block_off + 4)[0]

                # Parse individual relocations in this block
                num_relocs = (block_size - 8) // 2
                for j in range(min(num_relocs, 512)):
                    reloc_off = block_off + 8 + j * 2
                    if reloc_off + 2 > len(self._data):
                        break
                    type_offset = struct.unpack_from("<H", self._data, reloc_off)[0]
                    rtype = (type_offset >> 12) & 0xF
                    roffset = type_offset & 0xFFF

                    relocations.append({
                        "rva": hex(block_rva + roffset),
                        "type": rtype,
                        "block_size": block_size,
                    })

        except (struct.error, IndexError):
            pass

        return relocations[:100]  # Limit output for LLM consumption

    def _parse_debug_info(self) -> Optional[Dict[str, Any]]:
        """Parse PE debug information directory."""
        if self._optional_magic not in (0x10b, 0x20b):
            return None

        try:
            data_dir_offset = self._e_lfanew + 24 + (self._optional_magic == 0x20b and 106 or 70)
            dbg_rva = struct.unpack_from("<I", self._data, data_dir_offset + 5 * 8)[0]  # index 6
            dbg_size = struct.unpack_from("<I", self._data, data_dir_offset + 5 * 8 + 4)[0]

            if not dbg_rva or not dbg_size:
                return None

            dbg_off = self._rva_to_offset(dbg_rva)
            if dbg_off is None or dbg_off + 28 > len(self._data):
                return None

            dbg_type = struct.unpack_from("<I", self._data, dbg_off)[0]
            dbg_info_types = {
                1: "CODEVIEW",
                2: "FPO",
                3: "_MISC",
                4: "EXCEPTION",
                5: "FIXUP",
                6: "OMAP_TO_PDB",
                7: "PDB70",
            }

            return {
                "type": dbg_info_types.get(dbg_type, f"UNKNOWN({dbg_type})"),
                "size": dbg_size,
                "rva": hex(dbg_rva),
            }

        except (struct.error, IndexError):
            return None

    def _parse_dll_chars(self) -> List[str]:
        """Parse DLL characteristics flags."""
        result = []
        for bit, name in sorted(self.DLL_CHARACTERISTICS.items()):
            if self._dll_characteristics & bit:
                result.append(name)
        return result

    @staticmethod
    def _calculate_entropy(data: bytes) -> float:
        """Calculate Shannon entropy of data."""
        import math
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

    def _rva_to_offset(self, rva: int) -> Optional[int]:
        """Convert an RVA (Relative Virtual Address) to a file offset.

        Walks through section headers to find which section contains the RVA
        and calculates the corresponding file offset.
        """
        if not self._e_lfanew or not self._num_sections:
            return None

        opt_hdr_size = getattr(self, "_opt_hdr_size", 0)
        if not opt_hdr_size:
            opt_hdr_size = struct.unpack_from("<H", self._data, self._e_lfanew + 20)[0]
        sec_offset = self._e_lfanew + 24 + opt_hdr_size

        for i in range(min(self._num_sections, 96)):
            if sec_offset + 40 > len(self._data):
                break

            try:
                virt_addr = struct.unpack_from("<I", self._data, sec_offset + 12)[0]
                raw_size = struct.unpack_from("<I", self._data, sec_offset + 16)[0]
                raw_off = struct.unpack_from("<I", self._data, sec_offset + 20)[0]

                if virt_addr <= rva < virt_addr + max(raw_size, 1):
                    return rva - virt_addr + raw_off
            except (struct.error, IndexError):
                pass

            sec_offset += 40

        # Fallback: direct offset for unsectioned data
        if rva < len(self._data):
            return rva

        return None
