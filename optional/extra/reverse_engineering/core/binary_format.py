"""Binary format detection and identification.

Provides automatic binary format recognition, architecture detection,
and basic metadata extraction without external dependencies.
"""

from __future__ import annotations

import hashlib
import logging
import struct
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


logger = logging.getLogger(__name__)


# ── Enums ──────────────────────────────────────────────────────────────

class BinaryFormat(Enum):
    """Recognized binary file formats."""
    PE32 = auto()          # Windows 32-bit executable
    PE32Plus = auto()      # Windows 64-bit executable
    ELF = auto()           # Linux/Unix Executable and Linkable Format
    MachO32 = auto()       # macOS/iOS 32-bit
    MachO64 = auto()       # macOS/iOS 64-bit
    COFF = auto()          # Common Object File Format
    ELF_OBJECT = auto()    # ELF object file (.o)
    STATIC_LIBRARY = auto()# Static library (.a, .lib)
    WEBASSEMBLY = auto()   # WebAssembly (.wasm)
    INTEL_HEX = auto()     # Intel HEX format
    MOTOROLA_SREC = auto() # Motorola S-record
    FIRMWARE_IMAGE = auto()# Raw firmware image
    RAW_BINARY = auto()    # Unidentified raw binary
    UNKNOWN = auto()


class Architecture(Enum):
    """Target architectures."""
    X86 = "x86"
    X64 = "x64"
    ARM32 = "arm32"
    ARM64 = "arm64"
    MIPS = "mips"
    POWERPC = "powerpc"
    SPARC = "sparc"
    RISC_V = "riscv"
    WEBASSEMBLY = "wasm"
    UNKNOWN = "unknown"


class Bitness(Enum):
    """Execution mode."""
    BIT32 = 32
    BIT64 = 64
    UNKNOWN = -1


class Endianness(Enum):
    """Byte order."""
    LITTLE = "little-endian"
    BIG = "big-endian"
    UNKNOWN = "unknown"


# ── Data classes ───────────────────────────────────────────────────────

@dataclass
class SectionInfo:
    """Information about a binary section/segment."""
    name: str
    virtual_address: int
    virtual_size: int
    raw_offset: int
    raw_size: int
    permissions: str = ""  # e.g. "rwx", "rx"
    entropy: float = 0.0
    characteristics: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "virtual_address": hex(self.virtual_address),
            "virtual_size": self.virtual_size,
            "raw_offset": hex(self.raw_offset),
            "raw_size": self.raw_size,
            "permissions": self.permissions,
            "entropy": round(self.entropy, 4),
        }


@dataclass
class SymbolInfo:
    """Import or export symbol."""
    name: str
    address: int = 0
    ordinal: Optional[int] = None
    library: str = ""
    is_import: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "address": hex(self.address),
            "ordinal": self.ordinal,
            "library": self.library,
            "is_import": self.is_import,
        }


@dataclass
class BinaryMetadata:
    """Complete metadata for a binary file."""
    path: str
    format_type: BinaryFormat = BinaryFormat.UNKNOWN
    architecture: Architecture = Architecture.UNKNOWN
    bitness: Bitness = Bitness.UNKNOWN
    endianness: Endianness = Endianness.UNKNOWN
    entry_point: int = 0
    image_base: int = 0
    file_size: int = 0
    sha256: str = ""
    sections: List[SectionInfo] = field(default_factory=list)
    imports: List[SymbolInfo] = field(default_factory=list)
    exports: List[SymbolInfo] = field(default_factory=list)
    compiler: Optional[str] = None
    linker: Optional[str] = None
    characteristics: int = 0
    os_major: int = 0
    os_minor: int = 0
    subsystem: str = ""
    debug_info: bool = False
    packed: bool = False
    signature: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "format": self.format_type.name if isinstance(self.format_type, BinaryFormat) else str(self.format_type),
            "architecture": self.architecture.value if isinstance(self.architecture, Architecture) else str(self.architecture),
            "bitness": self.bitness.value if isinstance(self.bitness, Bitness) else self.bitness,
            "endianness": self.endianness.value if isinstance(self.endianness, Endianness) else str(self.endianness),
            "entry_point": hex(self.entry_point),
            "image_base": hex(self.image_base),
            "file_size": self.file_size,
            "sha256": self.sha256,
            "sections_count": len(self.sections),
            "imports_count": len(self.imports),
            "exports_count": len(self.exports),
            "compiler": self.compiler,
            "linker": self.linker,
            "characteristics": hex(self.characteristics) if self.characteristics else None,
            "os_version": f"{self.os_major}.{self.os_minor}" if (self.os_major or self.os_minor) else None,
            "subsystem": self.subsystem,
            "has_debug_info": self.debug_info,
            "is_packed": self.packed,
            "signature": self.signature,
        }


# ── Format detection ───────────────────────────────────────────────────

PE_MAGIC = b"MZ"
ELF_MAGIC = b"\x7fELF"
WASM_MAGIC_BYTES = b"\x00\x61\x73\x6d"       # \0asm
INTEL_HEX_START = b":"
SREC_MAGIC = b"S"

# Mach-O magic constants (as integers)
MACHO_32_LE = 0xcefaedfe     # CIGAM (little-endian interpretation of 0xcafebabe)
MACHO_32_BE = 0xfeedface     # MH_MAGIC (big-endian)
MACHO_64_LE = 0xfeedfacf     # MH_MAGIC_64 (big-endian magic interpreted as little-endian)
MACHO_64_BE = 0xcffaedfe     # CIGAM_64

# The parser code below refers to these names; they were never defined and
# every Mach-O detection path raised NameError. Real Mach-O magics:
# MH_MAGIC=0xfeedface, MH_CIGAM=0xcefaedfe, MH_MAGIC_64=0xfeedfacf,
# MH_CIGAM_64=0xcffaedfe.
MACHO_LE_MAGIC = 0xcefaedfe     # MH_CIGAM (32-bit, little-endian on disk)
MACHO_BE_MAGIC = 0xfeedface     # MH_MAGIC (32-bit, big-endian on disk)
MACHO_64_LE_MAGIC = 0xcffaedfe  # MH_CIGAM_64
MACHO_64_BE_MAGIC = 0xfeedfacf  # MH_MAGIC_64

# Mach-O magic as bytes for direct comparison in detect_format
MACHO_BYTES = {
    MACHO_32_LE: BinaryFormat.MachO32,
    MACHO_32_BE: BinaryFormat.MachO32,  # Same format, different endianness detected later
    MACHO_64_LE: BinaryFormat.MachO64,
    MACHO_64_BE: BinaryFormat.MachO64,
}

# COFF machine types for PE detection
COFF_MACHINE_TYPES = {
    0x14c: Architecture.X86,           # i386
    0x8664: Architecture.X64,          # AMD64
    0x1c0: Architecture.ARM32,         # ARM little-endian
    0xaa64: Architecture.ARM64,        # ARM64 little-endian
    0x366: Architecture.MIPS,          # MIPS R3000
    0x166: Architecture.MIPS,          # MIPS R4000
    0x200: Architecture.POWERPC,       # PowerPC
    0x1a2: Architecture.RISC_V,        # RISC-V
}

# ELF machine types
ELF_MACHINE_TYPES = {
    0x03: Architecture.X86,            # EM_386
    0x3E: Architecture.X64,            # EM_X86_64
    0x28: Architecture.ARM32,          # EM_ARM
    0xB7: Architecture.ARM64,          # EM_AARCH64
    0x08: Architecture.MIPS,           # EM_MIPS
    0x14: Architecture.POWERPC,        # EM_PPC
    0x15: Architecture.POWERPC,        # EM_PPC64
    0x2B: Architecture.SPARC,          # EM_SPARC
    0xF3: Architecture.RISC_V,         # EM_RISCV
}


def calculate_sha256(path: str) -> str:
    """Calculate SHA-256 hash of a file."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    break
                h.update(chunk)
    except (OSError, IOError):
        return ""
    return h.hexdigest()


def detect_format(data: bytes) -> BinaryFormat:
    """Detect binary format from file header magic bytes."""
    if len(data) < 4:
        return BinaryFormat.UNKNOWN

    # Check for PE (MZ header)
    if data[:2] == PE_MAGIC:
        # Determine PE32 vs PE32+ by reading Optional Header magic at offset e_lfanew + 24
        if len(data) >= 0x80:  # Need enough bytes for full MZ + DOS stub to reach e_lfanew
            try:
                e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
                opt_offset = e_lfanew + 24
                if opt_offset + 1 < len(data):
                    opt_magic = struct.unpack_from("<H", data, opt_offset)[0]
                    if opt_magic == 0x20b:
                        return BinaryFormat.PE32Plus
                    elif opt_magic == 0x10b:
                        return BinaryFormat.PE32
            except (struct.error, IndexError):
                pass
        return BinaryFormat.PE32

    # Check for ELF
    if data[:4] == ELF_MAGIC:
        ei_class = data[4] if len(data) > 4 else 0
        if ei_class not in (1, 2):
            return BinaryFormat.UNKNOWN

        # For minimal files that may lack e_type at offset 16, default to ELF
        if len(data) >= 18:
            ei_data = data[5] if len(data) > 5 else 1
            e_type = struct.unpack_from("<H", data, 16)[0] if ei_data == 1 else struct.unpack_from(">H", data, 16)[0]
            if e_type == 4:  # ET_REL -> object file
                return BinaryFormat.ELF_OBJECT

        return BinaryFormat.ELF

    # Check for Mach-O
    magic = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
    if magic in (MACHO_LE_MAGIC, MACHO_BE_MAGIC):
        return BinaryFormat.MachO32
    elif magic in (MACHO_64_LE_MAGIC, MACHO_64_BE_MAGIC):
        return BinaryFormat.MachO64

    # Check for WebAssembly
    if data[:4] == WASM_MAGIC_BYTES:
        return BinaryFormat.WEBASSEMBLY

    # Check for Intel HEX
    text_data = data.decode("ascii", errors="ignore")
    lines = text_data.strip().split("\n")
    hex_lines = [l for l in lines if l.startswith(":")]
    if len(hex_lines) > 2 and len(hex_lines) / max(len(lines), 1) > 0.8:
        return BinaryFormat.INTEL_HEX

    # Check for Motorola S-record
    srec_lines = [l.strip() for l in lines if l.startswith("S")]
    valid_srec = sum(1 for l in srec_lines if len(l) >= 4 and _is_valid_srec_checksum(l))
    if len(srec_lines) > 2 and valid_srec / max(len(srec_lines), 1) > 0.8:
        return BinaryFormat.MOTOROLA_SREC

    # Static library detection (archive)
    if len(data) >= 8 and data[0:8] == b"!<arch>\n":
        return BinaryFormat.STATIC_LIBRARY

    # COFF without MZ — check for standard COFF header at offset 0
    if len(data) >= 20:
        machine = struct.unpack_from("<H", data, 0)[0]
        if machine in COFF_MACHINE_TYPES and _looks_like_coff(data):
            return BinaryFormat.COFF

    # Mach-O detection — magic is stored in big-endian (network byte order) in the file
    if len(data) >= 4:
        magic_be = struct.unpack_from(">I", data, 0)[0]
        fmt = MACHO_BYTES.get(magic_be)
        if fmt is not None:
            return fmt

    # Raw firmware / binary blob detection heuristics
    if len(data) > 16:
        entropy = calculate_entropy(data[:min(len(data), 4096)])
        # High entropy + valid code byte patterns suggests raw binary/firmware
        if entropy > 6.5 and _has_binary_code_patterns(data):
            return BinaryFormat.FIRMWARE_IMAGE

    return BinaryFormat.UNKNOWN


def _is_valid_srec_checksum(line: str) -> bool:
    """Validate Motorola S-record checksum.

    Layout after the 'S' prefix: one type digit, then an even number of hex
    digits (count, address, data, checksum). The old ``s[:-2]`` kept the type
    digit and produced an odd-length hex string, so ``bytes.fromhex`` always
    raised and every record counted as invalid — S-record detection could
    never succeed.
    """
    try:
        s = line[1:]  # skip 'S' prefix
        if len(s) < 5 or len(s) % 2 != 1:
            return False
        data_bytes = bytes.fromhex(s[1:-2])  # count + address + data
        if len(data_bytes) < 3:
            return False
        cs = sum(data_bytes) & 0xFF
        expected = int(line[-2:], 16)
        return (cs + expected) & 0xFF == 0xFF
    except (ValueError, IndexError):
        return False


def _looks_like_coff(data: bytes) -> bool:
    """Heuristic check for raw COFF header."""
    if len(data) < 20:
        return False
    machine = struct.unpack_from("<H", data, 0)[0]
    num_sections = struct.unpack_from("<H", data, 2)[0]
    timestamp = struct.unpack_from("<I", data, 4)[0]
    if num_sections > 100 or timestamp == 0:
        return False
    # Check optional header magic (should be PE signature "PE\0\0")
    opt_offset = 20 + (struct.unpack_from("<H", data, 18)[0])
    if opt_offset + 4 <= len(data):
        pe_sig = data[opt_offset:opt_offset+4]
        return pe_sig == b"PE\x00\x00"
    return False


def _has_binary_code_patterns(data: bytes) -> bool:
    """Check if data contains patterns typical of compiled code."""
    # Look for common instruction byte sequences
    x86_patterns = [b"\x55\x89\xe5", b"\xff\x15", b"\xb8\x00\x00"]
    arm_patterns = [bytes([0xe1, 0x0a]), b"\x46"]
    count = 0
    for pattern in x86_patterns + arm_patterns:
        if pattern in data[:min(len(data), 2048)]:
            count += 1
    return count >= 1


# ── Architecture detection helpers ─────────────────────────────────────

def detect_architecture_pe(data: bytes, offset: int = 0) -> Tuple[Architecture, Bitness]:
    """Detect architecture from PE file header."""
    # Skip to COFF header at offset 0x3C (e_lfanew) then +20 for machine type
    if len(data) < 64:
        return Architecture.UNKNOWN, Bitness.UNKNOWN

    try:
        e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
        if e_lfanew >= len(data) - 4:
            return Architecture.UNKNOWN, Bitness.UNKNOWN

        # Check PE signature
        pe_sig = data[e_lfanew:e_lfanew+4]
        if pe_sig != b"PE\x00\x00":
            # Try raw offset for stripped binaries
            machine = struct.unpack_from("<H", data, 0)[0]
        else:
            machine = struct.unpack_from("<H", data, e_lfanew + 4)[0]

        arch = COFF_MACHINE_TYPES.get(machine) or Architecture.UNKNOWN

        # Determine bitness from Optional Header magic
        opt_offset = e_lfanew + 24 if pe_sig == b"PE\x00\x00" else 20
        if len(data) >= opt_offset + 2:
            opt_magic = struct.unpack_from("<H", data, opt_offset)[0]
            if opt_magic == 0x20b:
                bitness = Bitness.BIT64
            elif opt_magic == 0x10b:
                bitness = Bitness.BIT32
            else:
                bitness = Bitness.UNKNOWN
        else:
            bitness = Bitness.UNKNOWN

        return arch, bitness
    except (struct.error, IndexError):
        return Architecture.UNKNOWN, Bitness.UNKNOWN


def detect_architecture_elf(data: bytes) -> Tuple[Architecture, Bitness]:
    """Detect architecture from ELF file header."""
    if len(data) < 64:
        return Architecture.UNKNOWN, Bitness.UNKNOWN

    ei_class = data[4]  # 1=32-bit, 2=64-bit
    ei_data = data[5]   # 1=little-endian, 2=big-endian
    e_type = struct.unpack_from("<H", data, 16)[0] if ei_data == 1 else struct.unpack_from(">H", data, 16)[0]

    # Only process executable/dynamic types
    if e_type not in (2, 3):
        return Architecture.UNKNOWN, Bitness.UNKNOWN

    bitness = Bitness.BIT32 if ei_class == 1 else Bitness.BIT64

    if ei_data == 1:  # little-endian
        machine = struct.unpack_from("<H", data, 18)[0]
    else:
        machine = struct.unpack_from(">H", data, 18)[0]

    arch = ELF_MACHINE_TYPES.get(machine) or Architecture.UNKNOWN
    return arch, bitness


def detect_architecture_macho(data: bytes) -> Tuple[Architecture, Bitness]:
    """Detect architecture from Mach-O header."""
    if len(data) < 28:
        return Architecture.UNKNOWN, Bitness.UNKNOWN

    # Read magic as raw bytes interpreted in native endian (same endianness as the file was written in)
    magic = struct.unpack_from("<I", data, 0)[0]

    is_64 = False
    if magic == MACHO_64_LE:   # 0xfeedfacf - little-endian (MH_MAGIC_64)
        is_64 = True
    elif magic == MACHO_64_BE:   # 0xcffaedfe - big-endian (CIGAM_64)
        is_64 = True
    elif magic != MACHO_32_LE and magic != MACHO_32_BE:
        return Architecture.UNKNOWN, Bitness.UNKNOWN

    bitness = Bitness.BIT64 if is_64 else Bitness.BIT32

    # CPU type is at offset 4. Mach-O stores the header in the file's native
    # endianness, and a byte-swapped magic is also a valid magic (MH_CIGAM),
    # so the magic alone cannot settle endianness. Try both readings and
    # accept the one that names a known CPU type (little-endian first).
    mach_arch_map = {
        0x7: Architecture.X86,       # CPU_TYPE_X86
        0x8: Architecture.X64,       # CPU_TYPE_X86_64
        0xc: Architecture.ARM32,     # CPU_TYPE_ARM
        0x100000c: Architecture.ARM64,  # CPU_TYPE_ARM64
    }

    arch = Architecture.UNKNOWN
    for endian in ("<", ">"):
        try:
            cpu_type = struct.unpack_from(endian + "I", data, 4)[0]
        except struct.error:
            continue
        if cpu_type in mach_arch_map:
            arch = mach_arch_map[cpu_type]
            break
    return arch, bitness


# ── Entropy calculation ────────────────────────────────────────────────

def calculate_entropy(data: bytes) -> float:
    """Calculate Shannon entropy of data (0-8 range)."""
    import math
    if not data:
        return 0.0

    # Count byte frequencies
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


# ── Main identification function ───────────────────────────────────────

def identify_binary(path: str, max_bytes: int = 4096) -> Tuple[BinaryFormat, Architecture, Bitness, Endianness]:
    """Identify a binary file's format and architecture.

    Args:
        path: Path to the file.
        max_bytes: Maximum bytes to read for identification (default 4 KB).

    Returns:
        Tuple of (format, architecture, bitness, endianness).
    """
    try:
        file_size = Path(path).stat().st_size
    except OSError:
        return BinaryFormat.UNKNOWN, Architecture.UNKNOWN, Bitness.UNKNOWN, Endianness.UNKNOWN

    if file_size == 0:
        return BinaryFormat.UNKNOWN, Architecture.UNKNOWN, Bitness.UNKNOWN, Endianness.UNKNOWN

    read_size = min(max_bytes, max(file_size, 1))
    try:
        with open(path, "rb") as f:
            data = f.read(read_size)
    except (OSError, IOError):
        return BinaryFormat.UNKNOWN, Architecture.UNKNOWN, Bitness.UNKNOWN, Endianness.UNKNOWN

    fmt = detect_format(data)

    arch = Architecture.UNKNOWN
    bitness_val = Bitness.UNKNOWN
    endianness = Endianness.LITTLE  # default assumption

    if fmt in (BinaryFormat.PE32, BinaryFormat.PE32Plus):
        arch, bitness_val = detect_architecture_pe(data)
        endianness = Endianness.LITTLE  # PE is always little-endian

    elif fmt == BinaryFormat.ELF:
        if len(data) >= 6:
            ei_data = data[5]
            endianness = Endianness.BIG if ei_data == 2 else Endianness.LITTLE
        arch, bitness_val = detect_architecture_elf(data)

    elif fmt in (BinaryFormat.MachO32, BinaryFormat.MachO64):
        magic_le = struct.unpack_from("<I", data, 0)[0]
        is_big_endian = magic_le == MACHO_32_BE or magic_le == MACHO_64_BE
        endianness = Endianness.BIG if is_big_endian else Endianness.LITTLE
        arch, bitness_val = detect_architecture_macho(data)

    elif fmt == BinaryFormat.COFF:
        arch, bitness_val = detect_architecture_pe(data)  # COFF shares PE header layout for machine type
        endianness = Endianness.LITTLE

    return fmt, arch, bitness_val, endianness


def get_full_metadata(path: str) -> BinaryMetadata:
    """Get comprehensive metadata for a binary file.

    This is the main entry point — reads format-specific headers and
    returns structured information suitable for LLM consumption.
    """
    meta = BinaryMetadata(
        path=path,
        file_size=0,
        sha256="",
    )

    try:
        p = Path(path)
        if not p.exists():
            return meta
        meta.file_size = p.stat().st_size
    except OSError:
        return meta

    # Calculate hash (read entire file)
    meta.sha256 = calculate_sha256(path)

    # Identify format
    fmt, arch, bitness_val, endianness = identify_binary(path)
    meta.format_type = fmt
    meta.architecture = arch
    meta.bitness = bitness_val
    meta.endianness = endianness

    # Format-specific parsing
    if fmt == BinaryFormat.PE32 or fmt == BinaryFormat.PE32Plus:
        _parse_pe_headers(path, data=b"", meta=meta)
    elif fmt == BinaryFormat.ELF or fmt == BinaryFormat.ELF_OBJECT:
        _parse_elf_headers(path, data=b"", meta=meta)
    elif fmt in (BinaryFormat.MachO32, BinaryFormat.MachO64):
        _parse_macho_headers(path, data=b"", meta=meta)

    return meta


# ── Format-specific header parsers ─────────────────────────────────────

def _read_full_file(path: str) -> bytes:
    """Read entire file contents."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (OSError, IOError):
        return b""


def _parse_pe_headers(path: str, data: bytes = b"", meta: BinaryMetadata | None = None) -> BinaryMetadata:
    """Parse PE headers for metadata extraction."""
    if not data or len(data) < 64:
        data = _read_full_file(path)

    if meta is None:
        meta = BinaryMetadata(path=path, format_type=BinaryFormat.PE32)

    # Check MZ header
    if len(data) >= 2 and data[:2] == PE_MAGIC:
        try:
            e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]

            # PE signature
            if e_lfanew + 4 <= len(data):
                pe_sig = data[e_lfanew:e_lfanew+4]
                if pe_sig == b"PE\x00\x00":
                    # COFF header at e_lfanew+4
                    machine = struct.unpack_from("<H", data, e_lfanew + 4)[0]
                    meta.architecture = COFF_MACHINE_TYPES.get(machine) or Architecture.UNKNOWN

                    num_sections = struct.unpack_from("<H", data, e_lfanew + 6)[0]
                    timestamp = struct.unpack_from("<I", data, e_lfanew + 8)[0]
                    char_flags = struct.unpack_from("<H", data, e_lfanew + 18)[0]
                    meta.characteristics = char_flags

                    # Optional header
                    opt_offset = e_lfanew + 24
                    if len(data) >= opt_offset + 2:
                        opt_magic = struct.unpack_from("<H", data, opt_offset)[0]
                        if opt_magic == 0x20b:  # PE32+
                            meta.format_type = BinaryFormat.PE32Plus
                            meta.bitness = Bitness.BIT64
                            # ImageBase at offset +16 in PE32+ optional header
                            if len(data) >= opt_offset + 16 + 8:
                                meta.image_base = struct.unpack_from("<Q", data, opt_offset + 16)[0]
                        elif opt_magic == 0x10b:  # PE32
                            meta.format_type = BinaryFormat.PE32
                            meta.bitness = Bitness.BIT32
                            if len(data) >= opt_offset + 16 + 4:
                                meta.image_base = struct.unpack_from("<I", data, opt_offset + 16)[0]

                        # Entry point at offset +20 in optional header
                        if len(data) >= opt_offset + 20 + 4:
                            meta.entry_point = struct.unpack_from("<I", data, opt_offset + 20)[0]

                    # Parse sections (after COFF header + optional header size)
                    # COFF header starts at e_lfanew+4; SizeOfOptionalHeader is at COFF offset 16
                    opt_hdr_size = struct.unpack_from("<H", data, e_lfanew + 20)[0]
                    sec_offset = e_lfanew + 24 + opt_hdr_size
                    for i in range(min(num_sections, 96)):  # max 96 sections
                        if sec_offset + 40 > len(data):
                            break
                        sec_name = data[sec_offset:sec_offset+8].rstrip(b"\x00").decode("ascii", errors="replace")
                        virt_size = struct.unpack_from("<I", data, sec_offset + 8)[0]
                        virt_addr = struct.unpack_from("<I", data, sec_offset + 12)[0]
                        raw_sz = struct.unpack_from("<I", data, sec_offset + 16)[0]
                        raw_off = struct.unpack_from("<I", data, sec_offset + 20)[0]
                        sec_chars = struct.unpack_from("<I", data, sec_offset + 36)[0]

                        # Convert characteristics to permissions string
                        perms = ""
                        if sec_chars & 0x80000000:  # contains code
                            perms += "x"
                        elif sec_chars & 0x20000000:  # contains initialized data
                            perms += "w"
                        else:
                            perms += "r"

                        if sec_chars & 0x80000000 and not (sec_chars & 0x20000000):
                            perms = "rx"
                        elif sec_chars & 0x20000000:
                            perms = "rw" if not (sec_chars & 0xE0000020) else "rwx"

                        section = SectionInfo(
                            name=sec_name or f".section{i}",
                            virtual_address=virt_addr,
                            virtual_size=virt_size,
                            raw_offset=raw_off,
                            raw_size=raw_sz,
                            permissions=perms,
                        )
                        meta.sections.append(section)

                        sec_offset += 40

        except (struct.error, IndexError):
            pass

    # Check for packed indicators
    if meta.file_size > 0:
        section_entropies = []
        with open(path, "rb") as f:
            for sec in meta.sections[:16]:
                f.seek(sec.raw_offset)
                raw_data = f.read(min(sec.raw_size, 4096))
                if raw_data:
                    ent = calculate_entropy(raw_data)
                    section_entropies.append(ent)

        if section_entropies and max(section_entropies) > 7.2:
            meta.packed = True

    return meta


def _parse_elf_headers(path: str, data: bytes = b"", meta: BinaryMetadata | None = None) -> BinaryMetadata:
    """Parse ELF headers for metadata extraction."""
    if not data or len(data) < 64:
        data = _read_full_file(path)

    if meta is None:
        meta = BinaryMetadata(path=path, format_type=BinaryFormat.ELF)

    if len(data) < 52:
        return meta

    ei_class = data[4]
    ei_data = data[5]
    e_type = struct.unpack_from("<H", data, 16)[0] if ei_data == 1 else struct.unpack_from(">H", data, 16)[0]
    machine = struct.unpack_from("<H", data, 18)[0] if ei_data == 1 else struct.unpack_from(">H", data, 18)[0]

    meta.architecture = ELF_MACHINE_TYPES.get(machine) or Architecture.UNKNOWN
    meta.endianness = Endianness.BIG if ei_data == 2 else Endianness.LITTLE

    if ei_class == 2:
        meta.bitness = Bitness.BIT64
        fmt_size = 16  # sizeof(Elf64_Ehdr)
    else:
        meta.bitness = Bitness.BIT32
        fmt_size = 16

    e_entry = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, 24)[0]
    meta.entry_point = e_entry

    # ELF header size
    if len(data) >= 54:
        e_hsize = struct.unpack_from("<H", data, 36 + (0 if ei_data == 1 else 18))[0] if ei_class == 2 else struct.unpack_from("<H", data, 28)[0]

    # Parse program headers (segments)
    if len(data) >= 54:
        e_phoff = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, 32 + (0 if ei_data == 1 else 16))[0] if ei_class == 2 else struct.unpack_from("<I", data, 28)[0]
        e_phentsize = struct.unpack_from("<H" if ei_class == 2 else "<H", data, 34 + (0 if ei_data == 1 else 20))[0] if ei_class == 2 else struct.unpack_from("<H", data, 30)[0]
        e_phnum = struct.unpack_from("<H" if ei_class == 2 else "<H", data, 36 + (0 if ei_data == 1 else 22))[0] if ei_class == 2 else struct.unpack_from("<H", data, 32)[0]

        for i in range(min(e_phnum, 64)):
            off = e_phoff + i * max(e_phentsize, 56)
            if off + 56 > len(data):
                break
            p_type = struct.unpack_from("<I", data, off)[0]
            p_flags = struct.unpack_from("<I", data, off + 4)[0]
            p_offset = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 8)[0]
            p_vaddr = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 16)[0]
            p_filesz = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 32)[0]

            # PT_LOAD segments become sections
            if p_type == 1:  # PT_LOAD
                perms = ""
                if p_flags & 4:
                    perms += "r"
                if p_flags & 2:
                    perms += "w"
                if p_flags & 1:
                    perms += "x"
                section = SectionInfo(
                    name=f".segment{i}" if not meta.sections else "",
                    virtual_address=p_vaddr,
                    virtual_size=p_filesz,
                    raw_offset=p_offset,
                    raw_size=p_filesz,
                    permissions=perms or "---",
                )
                if i == 0 and e_entry > p_vaddr:
                    section.name = ".text"
                meta.sections.append(section)

    # Parse section headers for detailed info
    if len(data) >= 64:
        e_shoff = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, 32)[0] if ei_class == 2 else struct.unpack_from("<I", data, 28)[0]
        e_shentsize = struct.unpack_from("<H", data, 42 + (0 if ei_data == 1 else 28))[0] if ei_class == 2 else struct.unpack_from("<H", data, 38)[0]
        e_shnum = struct.unpack_from("<H", data, 44 + (0 if ei_data == 1 else 30))[0] if ei_class == 2 else struct.unpack_from("<H", data, 40)[0]

        # Section name string table index
        e_shstrndx = struct.unpack_from("<H", data, 46 + (0 if ei_data == 1 else 32))[0] if ei_class == 2 else struct.unpack_from("<H", data, 42)[0]

        # Get section header string table
        shstrtab_data = b""
        if e_shstrndx > 0 and e_shoff > 0:
            shstr_off = e_shoff + e_shstrndx * max(e_shentsize, 64)
            if shstr_off < len(data):
                sh_entsz = struct.unpack_from("<H", data, shstr_off + (58 if ei_class == 2 else 42))[0]
                sh_off = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, shstr_off + (32 if ei_class == 2 else 16))[0]
                if sh_off < len(data):
                    # Read null-terminated string table
                    end_idx = min(sh_off + e_shentsize * max(e_shnum, 1), len(data))
                    raw_strtab = data[sh_off:end_idx]
                    null_pos = raw_strtab.find(b"\x00")
                    if null_pos > 0:
                        shstrtab_data = raw_strtab[:null_pos]

        # Read section headers
        for i in range(e_shnum):
            off = e_shoff + i * max(e_shentsize, 64)
            if off + 64 > len(data):
                break
            sh_name_idx = struct.unpack_from("<I", data, off)[0]
            sh_type = struct.unpack_from("<I" if ei_class == 2 else "<I", data, off + 4)[0]
            sh_flags = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 8)[0]
            sh_addr = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 16)[0]
            sh_offset = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 24)[0]
            sh_size = struct.unpack_from("<Q" if ei_class == 2 else "<I", data, off + 32)[0]

            # Get section name from string table
            sec_name = f".section{i}"
            if shstrtab_data and sh_name_idx < len(shstrtab_data):
                end = shstrtab_data.find(b"\x00", sh_name_idx)
                if end > sh_name_idx:
                    sec_name = shstrtab_data[sh_name_idx:end].decode("ascii", errors="replace")

            # Skip non-content sections for entropy calculation
            perms = ""
            if sh_flags & 0x4:  # SHF_ALLOC (writable)
                perms += "r"
            else:
                perms += "-"

            section = SectionInfo(
                name=sec_name or f".section{i}",
                virtual_address=sh_addr,
                virtual_size=sh_size,
                raw_offset=sh_offset,
                raw_size=sh_size,
                permissions=perms,
            )

            # Calculate entropy for allocatable sections
            if sh_flags & 0x4 and sh_size > 16:
                with open(path, "rb") as f:
                    f.seek(sh_offset)
                    sec_data = f.read(min(sh_size, 8192))
                    if sec_data:
                        section.entropy = round(calculate_entropy(sec_data), 4)

            meta.sections.append(section)


def _parse_macho_headers(path: str, data: bytes = b"", meta: BinaryMetadata | None = None) -> BinaryMetadata:
    """Parse Mach-O headers for metadata extraction."""
    if not data or len(data) < 28:
        data = _read_full_file(path)

    if meta is None:
        meta = BinaryMetadata(path=path, format_type=BinaryFormat.MachO64)

    if len(data) < 28:
        return meta

    magic = struct.unpack_from("<I", data, 0)[0]

    is_64 = magic in (MACHO_64_LE_MAGIC, MACHO_64_BE_MAGIC)
    is_big_endian = magic in (MACHO_BE_MAGIC, MACHO_64_BE_MAGIC)
    fmt = BinaryFormat.MachO64 if is_64 else BinaryFormat.MachO32
    meta.format_type = fmt

    # cputype lives in the file's native endianness; the magic alone cannot
    # settle it (MH_CIGAM is the byte swap of MH_MAGIC). Try both readings and
    # accept the one that names a known CPU type, like detect_architecture_macho.
    mach_map = {
        0x7: Architecture.X86,
        0x8: Architecture.X64,
        0xc: Architecture.ARM32,
        0x100000c: Architecture.ARM64,
    }
    cpu_type = 0
    for endian in ("<", ">"):
        try:
            candidate = struct.unpack_from(endian + "I", data, 4)[0]
        except struct.error:
            continue
        if candidate in mach_map:
            cpu_type = candidate
            break
    meta.architecture = mach_map.get(cpu_type) or Architecture.UNKNOWN

    meta.bitness = Bitness.BIT64 if is_64 else Bitness.BIT32
    meta.endianness = Endianness.BIG if is_big_endian else Endianness.LITTLE

    # Load command offset and count
    cmd_offset = 28 + (24 if is_64 else 28)
    magic_size = 28 + (24 if is_64 else 28)

    if len(data) < magic_size:
        return meta

    ncmds = struct.unpack_from("<I", data, magic_size)[0]
    cmdsize = struct.unpack_from("<I", data, magic_size + 4)[0]

    # Parse load commands to find entry point and segments
    off = magic_size + 8
    for _ in range(min(ncmds, 128)):
        if off + 8 > len(data):
            break
        cmd = struct.unpack_from("<I", data, off)[0]
        cmdsz = struct.unpack_from("<I", data, off + 4)[0]

        # LC_MAIN (offset to entry) — number 0x2C
        if cmd == 0x2C and is_64:
            wpoff = struct.unpack_from("<Q", data, off + 8)[0]
            wpsize = struct.unpack_from("<Q", data, off + 16)[0]
            meta.entry_point = int(wpoff)
        # LC_UNIXTHREAD (32-bit entry point) — number 0x15
        elif cmd == 0x15 and not is_64:
            # Thread state follows; skip to find PC register
            pass

        off += cmdsz

    return meta
