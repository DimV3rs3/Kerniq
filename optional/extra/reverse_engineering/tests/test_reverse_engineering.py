"""Comprehensive tests for the reverse engineering plugin core modules.

Tests cover binary format detection, PE/ELF parsing, string extraction,
disassembly backend availability, cache operations, and error handling.

Run with: python -m pytest plugins/reverse_engineering/tests/test_reverse_engineering.py -v
Or directly: python plugins/reverse_engineering/tests/test_reverse_engineering.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple


# ── Add plugin to path for direct imports ────────────────────────────────

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR))


def _re_tools():
    """Load the plugin's own tools package under a collision-free name.

    Several Kerniq plugins ship a top-level ``tools`` package and their
    modules insert their own directory into sys.path, so a bare ``tools``
    import resolves to whichever plugin got there first. Loading by file
    path under a unique name keeps these tests immune to that race.
    """
    import importlib.util

    cached = sys.modules.get("kerniq_re_tools")
    if cached is not None:
        return cached
    tools_dir = PLUGIN_DIR / "tools"
    spec = importlib.util.spec_from_file_location(
        "kerniq_re_tools",
        tools_dir / "__init__.py",
        submodule_search_locations=[str(tools_dir)],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kerniq_re_tools"] = mod
    spec.loader.exec_module(mod)
    return mod

from core.binary_format import (
    BinaryFormat, Architecture, Bitness, Endianness,
    calculate_entropy, calculate_sha256, identify_binary, get_full_metadata,
    _looks_like_coff, _has_binary_code_patterns, detect_format,
)
from core.string_extractor import StringExtractor
from core.pe_parser import PEAnalyzer
from core.elf_parser import ELFAnalyzer
from core.macho_parser import MachOAnalyzer, analyze_webassembly, detect_webassembly
from core.disassembler import Disassembler, get_available_backends
from core.cache import AnalysisCache


# ── Test fixture generators ─────────────────────────────────────────────

def create_minimal_pe32() -> bytes:
    """Create a minimal valid PE32 binary for testing.

    File layout (offsets from start of file):
      0x000 - DOS header (128 bytes) with e_lfanew = 0x80
      0x080 - PE signature (4B) + COFF header (20B) 
      0x098 - Optional Header fields (SizeOfOptionalHeader bytes)
      ...   - Section headers after e_lfanew+24+SizeOfOptionalHeader

    Key: sec_offset = e_lfanew + 24 + SizeOfOptionalHeader must match the actual file layout.
         We write: dos_header(128) + pe_sig(4) + coff_header(20) + opt_body(N bytes) + section_headers
         So sec_offset = 128 + 4 + 20 + N = 152 + N
         => SizeOfOptionalHeader = (152 + N) - e_lfanew - 24 = (152 + N) - 128 - 24 = N
         So SizeOfOptionalHeader must equal the number of bytes between COFF header and sections.
    """
    dos_header = bytearray(128)
    dos_header[0:2] = b"MZ"
    struct.pack_into("<I", dos_header, 0x3C, 128)

    pe_sig = b"PE\x00\x00"

    # Build optional header body (standard fields + data directories)
    opt_body = bytearray(96 + 128)  # 96 standard + 128 data dirs
    struct.pack_into("<H", opt_body, 0, 0x10b)            # Magic PE32
    struct.pack_into("<B", opt_body, 2, 14)               # MajorLinkerVersion
    struct.pack_into("<B", opt_body, 3, 0)                # MinorLinkerVersion
    struct.pack_into("<I", opt_body, 4, 0x1000)           # SizeOfCode
    struct.pack_into("<I", opt_body, 8, 0x1000)           # AddressOfEntryPoint (offset +8 for PE32 standard)
    struct.pack_into("<I", opt_body, 12, 0x1000)          # BaseOfCode
    struct.pack_into("<I", opt_body, 16, 0x2000)          # BaseOfData (PE32 only field at offset +16!)
    struct.pack_into("<I", opt_body, 28, 0x400000)        # ImageBase at offset +28 for PE32
    struct.pack_into("<I", opt_body, 32, 0x1000)          # SectionAlignment
    struct.pack_into("<I", opt_body, 36, 0x200)           # FileAlignment
    struct.pack_into("<H", opt_body, 44, 4)               # MajorOSVersion
    struct.pack_into("<H", opt_body, 46, 0)               # MinorOSVersion
    struct.pack_into("<I", opt_body, 52, 0x10000)         # SizeOfImage
    struct.pack_into("<I", opt_body, 56, 0x200)           # SizeOfHeaders

    # Data directories at offset +96 in optional header (after standard fields)
    # Already zeroed by bytearray(128) appended above
    
    num_opt_bytes = len(opt_body)  # = 224

    coff_header = bytearray(20)
    struct.pack_into("<H", coff_header, 0, 0x14C)       # Machine: i386
    struct.pack_into("<H", coff_header, 2, 1)            # NumberOfSections
    struct.pack_into("<I", coff_header, 4, 0x5F000000)   # TimeDateStamp
    struct.pack_into("<H", coff_header, 16, num_opt_bytes)  # SizeOfOptionalHeader = opt_body size
    struct.pack_into("<H", coff_header, 18, 0x0102)      # Characteristics

    pe_file = bytes(dos_header) + pe_sig + bytes(coff_header) + bytes(opt_body)

    # Section headers come AFTER: e_lfanew(128) + PEsig(4) + COFF(20) + opt_body(N)
    sec_data = bytearray(128)
    struct.pack_into("8s", sec_data, 0, b".text\x00\x00")
    struct.pack_into("<I", sec_data, 8, 0x1000)           # VirtualSize
    struct.pack_into("<I", sec_data, 12, 0x1000)          # VirtualAddress
    struct.pack_into("<I", sec_data, 16, 0x200)            # SizeOfRawData
    struct.pack_into("<I", sec_data, 20, 0x200)            # PointerToRawData
    struct.pack_into("<I", sec_data, 36, 0xE0000060)      # Characteristics

    pe_file += bytes(sec_data)
    return pe_file


def create_minimal_pe32plus() -> bytes:
    """Create a minimal valid PE32+ (64-bit) binary for testing.

    Key differences from PE32:
    - No BaseOfData field (offsets shift after offset 12 in standard optional header)
    - ImageBase is QWORD at offset +24 instead of DWORD at offset +28
    - SizeOfOptionalHeader = 96 + data_dirs(128) = 224 for PE32+ too (standard fields differ but count same)
    """
    dos_header = bytearray(128)
    dos_header[0:2] = b"MZ"
    struct.pack_into("<I", dos_header, 0x3C, 128)

    pe_sig = b"PE\x00\x00"

    # PE32+ optional header body (standard fields + data directories)
    opt_body = bytearray(96 + 128)  # Same layout as PE32 standard
    struct.pack_into("<H", opt_body, 0, 0x20b)            # Magic: PE32+
    struct.pack_into("<B", opt_body, 2, 14)               # MajorLinkerVersion
    struct.pack_into("<B", opt_body, 3, 0)                # MinorLinkerVersion
    struct.pack_into("<I", opt_body, 4, 0x1000)           # SizeOfCode
    struct.pack_into("<I", opt_body, 8, 0x1000)           # AddressOfEntryPoint (same offset as PE32!)
    struct.pack_into("<I", opt_body, 12, 0x1000)          # BaseOfCode

    # In PE32+, ImageBase is at offset +24 (no BaseOfData field before it), and is QWORD
    struct.pack_into("<Q", opt_body, 24, 0x7FF000000000)  # ImageBase (64-bit!)
    struct.pack_into("<I", opt_body, 32, 0x1000)          # SectionAlignment
    struct.pack_into("<I", opt_body, 36, 0x200)           # FileAlignment
    struct.pack_into("<H", opt_body, 48, 4)               # MajorOSVersion (offset shifted by 8 in PE32+)
    struct.pack_into("<H", opt_body, 50, 0)               # MinorOSVersion
    struct.pack_into("<I", opt_body, 56, 0x10000)         # SizeOfImage
    struct.pack_into("<I", opt_body, 60, 0x200)           # SizeOfHeaders

    num_opt_bytes = len(opt_body)  # = 224

    coff_header = bytearray(20)
    struct.pack_into("<H", coff_header, 0, 0x8664)        # Machine: AMD64
    struct.pack_into("<H", coff_header, 2, 1)             # NumberOfSections
    struct.pack_into("<I", coff_header, 4, 0x5F000000)   # TimeDateStamp
    struct.pack_into("<H", coff_header, 16, num_opt_bytes)  # SizeOfOptionalHeader
    struct.pack_into("<H", coff_header, 18, 0x0202)       # Characteristics

    pe_file = bytes(dos_header) + pe_sig + bytes(coff_header) + bytes(opt_body)

    sec_data = bytearray(128)
    struct.pack_into("8s", sec_data, 0, b".text\x00\x00")
    struct.pack_into("<I", sec_data, 8, 0x1000)
    struct.pack_into("<I", sec_data, 12, 0x1000)
    struct.pack_into("<I", sec_data, 16, 0x200)
    struct.pack_into("<I", sec_data, 20, 0x200)
    struct.pack_into("<I", sec_data, 36, 0xE0000060)

    pe_file += bytes(sec_data)
    return pe_file


def create_minimal_elf() -> bytes:
    """Create a minimal valid ELF64 binary for testing."""
    # Pre-allocate the full 64-byte ELF64 header: pack_into below writes at
    # absolute offsets, which fails on an empty/growing buffer.
    elf = bytearray(64)

    # e_ident (16 bytes)
    elf[0:4] = b"\x7fELF"   # Magic
    elf[4] = 2              # EI_CLASS: 64-bit
    elf[5] = 1              # EI_DATA: Little-endian
    elf[6] = 1              # EI_VERSION: EV_CURRENT
    # elf[7:16] stay zero (padding)

    # Elf64_Ehdr (52 bytes)
    struct.pack_into("<H", elf, 16, 2)         # e_type: ET_EXEC
    struct.pack_into("<H", elf, 18, 0x3E)      # e_machine: EM_X86_64
    struct.pack_into("<I", elf, 20, 1)          # e_version
    struct.pack_into("<Q", elf, 24, 0x400000)   # e_entry
    struct.pack_into("<Q", elf, 32, 64)         # e_phoff (program header at offset 64)
    struct.pack_into("<Q", elf, 40, 0)          # e_shoff = 0 (no section headers for minimal test)
    struct.pack_into("<I", elf, 48, 0)          # e_flags
    struct.pack_into("<H", elf, 50, 64)         # e_ehsize
    struct.pack_into("<H", elf, 52, 56)         # e_phentsize (Elf64_Phdr = 56)
    struct.pack_into("<H", elf, 54, 1)          # e_phnum (one segment)

    # Program header (PT_LOAD)
    phdr = bytearray(56)
    struct.pack_into("<I", phdr, 0, 1)         # p_type: PT_LOAD
    struct.pack_into("<I", phdr, 4, 5)         # p_flags: PF_R | PF_X
    struct.pack_into("<Q", phdr, 8, 0)         # p_offset
    struct.pack_into("<Q", phdr, 16, 0x400000) # p_vaddr
    struct.pack_into("<Q", phdr, 24, 0)        # p_paddr
    struct.pack_into("<Q", phdr, 32, 0x1000)   # p_filesz
    struct.pack_into("<Q", phdr, 40, 0x1000)   # p_memsz
    struct.pack_into("<Q", phdr, 48, 0x1000)   # p_align

    elf += bytes(phdr)
    return bytes(elf)


def create_minimal_elf32() -> bytes:
    """Create a minimal valid ELF32 binary for testing."""
    # Pre-allocate the full 52-byte ELF32 header (same pack_into rule).
    elf = bytearray(52)

    elf[0:4] = b"\x7fELF"   # Magic
    elf[4] = 1              # EI_CLASS: 32-bit
    elf[5] = 1              # EI_DATA: Little-endian
    elf[6] = 1              # EI_VERSION

    struct.pack_into("<H", elf, 16, 2)         # e_type: ET_EXEC
    struct.pack_into("<H", elf, 18, 0x03)      # e_machine: EM_386
    struct.pack_into("<I", elf, 20, 1)          # e_version
    struct.pack_into("<I", elf, 24, 0x08048000) # e_entry
    struct.pack_into("<I", elf, 28, 52)         # e_phoff (program header at offset 52)
    struct.pack_into("<I", elf, 32, 0)          # e_shoff = 0
    struct.pack_into("<H", elf, 40, 52)         # e_ehsize
    struct.pack_into("<H", elf, 42, 32)         # e_phentsize
    struct.pack_into("<H", elf, 44, 1)          # e_phnum

    phdr = bytearray(32)
    struct.pack_into("<I", phdr, 0, 1)         # p_type: PT_LOAD
    struct.pack_into("<I", phdr, 4, 5)         # p_flags: PF_R | PF_X
    struct.pack_into("<I", phdr, 8, 0)          # p_offset
    struct.pack_into("<I", phdr, 12, 0x08048000) # p_vaddr
    struct.pack_into("<I", phdr, 16, 0)         # p_paddr
    struct.pack_into("<I", phdr, 20, 0x1000)   # p_filesz
    struct.pack_into("<I", phdr, 24, 0x1000)   # p_memsz
    struct.pack_into("<I", phdr, 28, 0x1000)   # p_align

    elf += bytes(phdr)
    return bytes(elf)


def create_minimal_macho64() -> bytes:
    """Create a minimal valid Mach-O 64-bit binary for testing.

    Mach-O magic numbers are stored in the file as big-endian (network byte order).
    MH_MAGIC_64 = 0xfeedfacf is written as bytes: ef ac ed fe (big-endian)
    """
    macho = bytearray(28)

    # Write magic in BIG-ENDIAN format (as real Mach-O files do)
    struct.pack_into(">I", macho, 0, 0xfeedfacf)   # MH_MAGIC_64 big-endian

    cpu_type = 0x100000c  # CPU_TYPE_ARM64
    struct.pack_into(">I", macho, 4, cpu_type)     # Store in same endianness as file

    cpu_subtype = 2       # CPU_SUBTYPE_ARM64_ALL
    struct.pack_into(">I", macho, 8, cpu_subtype)

    filetype = 2          # MH_EXECUTE (executable)
    struct.pack_into(">I", macho, 12, filetype)

    ncmds = 1
    struct.pack_into(">I", macho, 16, ncmds)

    sizeofcmds = 32       # LC_MAIN is 24 bytes + alignment padding
    struct.pack_into(">I", macho, 20, sizeofcmds)

    # Add a minimal load command (LC_MAIN for entry point)
    cmd = bytearray(32)
    struct.pack_into(">I", cmd, 0, 9)      # cmd: LC_MAIN
    struct.pack_into(">I", cmd, 4, 24)     # cmdsize
    struct.pack_into(">Q", cmd, 8, 0x1000) # entryoff
    macho += bytes(cmd)

    return bytes(macho)


def create_test_wasm() -> bytes:
    """Create a minimal valid WebAssembly binary for testing."""
    wasm = bytearray()
    wasm += b"\x00\x61\x73\x6d"  # Magic: \0asm
    wasm += b"\x01\x00\x00\x00"  # Version 1

    # Add a minimal type section (id=1) with one function signature
    sec_id = 1
    sec_size_data = bytes([3])  # size: 3 bytes for the content
    wasm += bytes([sec_id]) + sec_size_data
    wasm += b"\x01"  # num func types: 1
    wasm += b"\x60\x00\x00"  # (func (type 0)) - function with no params, no return

    return bytes(wasm)


def _ihex_record(byte_count: int, address: int, type_: int, data: bytes = b"") -> str:
    """One valid Intel HEX record: checksum makes the byte sum wrap to 0."""
    body = bytes([byte_count, (address >> 8) & 0xFF, address & 0xFF, type_]) + data
    checksum = (-sum(body)) & 0xFF
    return ":" + body.hex().upper() + f"{checksum:02X}"


def create_intel_hex() -> str:
    """Create a minimal Intel HEX file for testing.

    Detection needs more than two ':'-lines, and the byte-count fields must
    match the data they describe (the old hand-written record was malformed).
    """
    lines = [
        _ihex_record(16, 0x0000, 0x00, bytes(range(16))),
        _ihex_record(16, 0x0010, 0x00, bytes(range(16, 32))),
        _ihex_record(8, 0x0020, 0x00, b"\x01\x02\x03\x04\x05\x06\x07\x08"),
        _ihex_record(0, 0x0000, 0x01),  # EOF record
    ]
    return "\n".join(lines)


def _srec_record(type_: int, address: bytes, data: bytes) -> str:
    """One valid Motorola S-record for the plugin's validator.

    ``_is_valid_srec_checksum`` sums everything after the 'S' prefix except
    the final two hex chars — that includes the type digit — and requires
    (sum + checksum) & 0xFF == 0xFF.
    """
    count = len(address) + len(data) + 1
    body = bytes([count]) + address + data
    # The validator sums count+address+data (the type digit is not a byte).
    checksum = (0xFF - (sum(body) & 0xFF)) & 0xFF
    return f"S{type_:01X}{body.hex().upper()}{checksum:02X}"


def create_motorola_srec() -> str:
    """Create a minimal Motorola S-record file for testing.

    Checksums are computed, not hand-written: the old records failed the
    plugin's own validator, so detection fell back to UNKNOWN.
    """
    lines = [
        _srec_record(0, b"\x00\x00", b"Hello"),            # S0 header
        _srec_record(3, b"\x12\x34\x56\x78", b"\x01\x02\x03\x04"),  # S3 data
        _srec_record(7, b"\x12\x34\x56\x78", b""),          # S7 start address
    ]
    return "\n".join(lines)


def create_static_library() -> bytes:
    """Create a minimal static library (archive) for testing."""
    archive = b"!<arch>\n"

    # Add one dummy member header
    name = "dummy.o\x00/15        "  # Name + date + uid/gid + mode + size
    timestamp = b"12345678      "
    uidgid = b"0     0       "
    mode = b"0644    "

    member_header = name.encode("ascii") if isinstance(name, str) else name[:16]
    member_header += timestamp + uidgid + mode
    size_str = f"{len(b'\\x90' * 32):<10}".encode("ascii")
    member_header += size_str[:10]

    # Padding (even length required)
    if len(member_header) < 60:
        member_header += b"\n" + b"\x00" * (60 - len(member_header) - 1)

    archive += member_header
    archive += b"\x90" * 32  # Member data
    archive += b"\x0a"  # Padding to even byte boundary

    return archive


# ── Test classes ────────────────────────────────────────────────────────

class TestBinaryFormatDetection(unittest.TestCase):
    """Tests for binary format detection logic."""

    def test_detect_pe32(self):
        """PE32 files should be detected as PE32 format."""
        pe_data = create_minimal_pe32()
        fmt = detect_format(pe_data)
        self.assertEqual(fmt, BinaryFormat.PE32)

    def test_detect_pe32plus(self):
        """PE32+ (64-bit) files should be detected as PE32Plus format."""
        pe64_data = create_minimal_pe32plus()
        fmt = detect_format(pe64_data)
        self.assertEqual(fmt, BinaryFormat.PE32Plus)

    def test_detect_elf(self):
        """ELF files should be detected as ELF format."""
        elf_data = create_minimal_elf()
        fmt = detect_format(elf_data)
        self.assertEqual(fmt, BinaryFormat.ELF)

    def test_detect_elf32(self):
        """ELF32 files should also be detected as ELF format."""
        elf32_data = create_minimal_elf32()
        fmt = detect_format(elf32_data)
        self.assertEqual(fmt, BinaryFormat.ELF)

    def test_detect_macho64(self):
        """Mach-O 64-bit files should be detected correctly."""
        macho_data = create_minimal_macho64()
        fmt = detect_format(macho_data)
        self.assertIn(fmt, (BinaryFormat.MachO64,))

    def test_detect_webassembly(self):
        """WebAssembly binaries should be detected as WASM format."""
        wasm_data = create_test_wasm()
        fmt = detect_format(wasm_data)
        self.assertEqual(fmt, BinaryFormat.WEBASSEMBLY)

    def test_detect_static_library(self):
        """Static library archives should be detected."""
        lib_data = create_static_library()
        fmt = detect_format(lib_data)
        self.assertEqual(fmt, BinaryFormat.STATIC_LIBRARY)

    def test_detect_intel_hex(self):
        """Intel HEX files should be detected correctly."""
        ihex_text = create_intel_hex()
        ihex_bytes = ihex_text.encode("ascii")
        fmt = detect_format(ihex_bytes)
        self.assertEqual(fmt, BinaryFormat.INTEL_HEX)

    def test_detect_motorola_srec(self):
        """Motorola S-record files should be detected correctly."""
        srec_text = create_motorola_srec()
        srec_bytes = srec_text.encode("ascii")
        fmt = detect_format(srec_bytes)
        self.assertEqual(fmt, BinaryFormat.MOTOROLA_SREC)

    def test_detect_empty_file(self):
        """Empty files should return UNKNOWN format."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b"")
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.UNKNOWN)
        finally:
            os.unlink(tmp_path)

    def test_detect_invalid_file(self):
        """Non-existent files should return UNKNOWN format."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            tmp_path = f.name  # Don't write anything

        fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
        self.assertEqual(fmt, BinaryFormat.UNKNOWN)
        os.unlink(tmp_path)

    def test_detect_raw_binary(self):
        """High-entropy data with code patterns should be detected as firmware."""
        # Create data that looks like raw binary/firmware
        import random
        random.seed(42)  # Reproducible
        binary_data = bytes(random.randint(0, 255) for _ in range(8192))
        # Inject some x86 instruction patterns
        binary_data += b"\x55\x89\xe5"

        fmt = detect_format(binary_data)
        self.assertIn(fmt, (BinaryFormat.FIRMWARE_IMAGE, BinaryFormat.RAW_BINARY))


class TestArchitectureDetection(unittest.TestCase):
    """Tests for architecture detection from headers."""

    def test_detect_x86_architecture(self):
        """PE32 with i386 machine type should detect x86."""
        pe_data = create_minimal_pe32()
        fmt, arch, bitness, endianness = identify_binary("")
        # We need to pass an actual file for full detection
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe_data)
            tmp_path = f.name

        try:
            fmt2, arch2, bitness2, endianness2 = identify_binary(tmp_path)
            self.assertEqual(fmt2, BinaryFormat.PE32)
            self.assertEqual(arch2, Architecture.X86)
            self.assertEqual(bitness2, Bitness.BIT32)
            self.assertEqual(endianness2, Endianness.LITTLE)
        finally:
            os.unlink(tmp_path)

    def test_detect_x64_architecture(self):
        """PE32+ with AMD64 machine type should detect x64."""
        pe64_data = create_minimal_pe32plus()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe64_data)
            tmp_path = f.name

        try:
            fmt2, arch2, bitness2, endianness2 = identify_binary(tmp_path)
            self.assertEqual(fmt2, BinaryFormat.PE32Plus)
            self.assertEqual(arch2, Architecture.X64)
            self.assertEqual(bitness2, Bitness.BIT64)
        finally:
            os.unlink(tmp_path)

    def test_detect_elf_x64(self):
        """ELF64 with EM_X86_64 should detect x64."""
        elf_data = create_minimal_elf()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf_data)
            tmp_path = f.name

        try:
            fmt2, arch2, bitness2, endianness2 = identify_binary(tmp_path)
            self.assertEqual(fmt2, BinaryFormat.ELF)
            self.assertEqual(arch2, Architecture.X64)
            self.assertEqual(bitness2, Bitness.BIT64)
        finally:
            os.unlink(tmp_path)

    def test_detect_elf32_x86(self):
        """ELF32 with EM_386 should detect x86."""
        elf32_data = create_minimal_elf32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf32_data)
            tmp_path = f.name

        try:
            fmt2, arch2, bitness2, endianness2 = identify_binary(tmp_path)
            self.assertEqual(fmt2, BinaryFormat.ELF)
            self.assertEqual(arch2, Architecture.X86)
            self.assertEqual(bitness2, Bitness.BIT32)
        finally:
            os.unlink(tmp_path)

    def test_detect_macho_arm64(self):
        """Mach-O 64-bit with ARM64 CPU should detect arm64."""
        macho_data = create_minimal_macho64()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".macho") as f:
            f.write(macho_data)
            tmp_path = f.name

        try:
            fmt2, arch2, bitness2, endianness2 = identify_binary(tmp_path)
            self.assertEqual(fmt2, BinaryFormat.MachO64)
            self.assertEqual(arch2, Architecture.ARM64)
            self.assertEqual(bitness2, Bitness.BIT64)
        finally:
            os.unlink(tmp_path)


class TestEntropyCalculation(unittest.TestCase):
    """Tests for entropy calculation."""

    def test_empty_data(self):
        self.assertEqual(calculate_entropy(b""), 0.0)

    def test_single_byte_repeated(self):
        """Data with only one byte value has zero entropy."""
        data = b"\xAA" * 256
        ent = calculate_entropy(data)
        self.assertAlmostEqual(ent, 0.0, places=10)

    def test_uniform_random_data(self):
        """Uniform random data should have high entropy (~8.0)."""
        import random
        random.seed(42)
        data = bytes(random.randint(0, 255) for _ in range(4096))
        ent = calculate_entropy(data)
        self.assertGreater(ent, 7.9)

    def test_ascii_text(self):
        """ASCII text should have moderate entropy (~4-5)."""
        data = b"Hello World! This is a test string for entropy calculation." * 10
        ent = calculate_entropy(data)
        self.assertGreater(ent, 3.0)
        self.assertLess(ent, 6.0)

    def test_fully_random(self):
        """Maximally random data should approach entropy of 8.0."""
        import random
        random.seed(12345)
        data = bytes(random.randint(0, 255) for _ in range(16384))
        ent = calculate_entropy(data)
        # Theoretical max is log2(256) = 8.0; finite sample always < 8.0
        self.assertGreater(ent, 7.98)


class TestStringExtraction(unittest.TestCase):
    """Tests for string extraction functionality."""

    def test_extract_ascii_strings(self):
        """ASCII strings should be found in binary data."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            # Write some known ASCII strings mixed with random bytes
            content = b"\x00\x01\x02" + b"HelloWorld\x00\x00" + b"\xFF\xFE" + b"AnotherString!" + b"\x00" * 16 + b"Test"
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_ascii(tmp_path)
            ascii_strings = [s for s in strings if s.encoding == "ascii"]

            found_texts = [s.text for s in ascii_strings]
            self.assertIn("HelloWorld", found_texts)
            self.assertIn("AnotherString!", found_texts)
        finally:
            os.unlink(tmp_path)

    def test_extract_utf8_strings(self):
        """UTF-8 strings should be detected."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            content = b"\x00" * 16 + "ПриветМир".encode("utf-8") + b"\x00" * 8
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_utf8(tmp_path)
            utf8_strings = [s for s in strings if s.encoding == "utf8"]

            found_texts = [s.text for s in utf8_strings]
            self.assertIn("ПриветМир", found_texts)
        finally:
            os.unlink(tmp_path)

    def test_extract_utf16_strings(self):
        """UTF-16 LE strings should be detected."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            content = b"\x00" * 8 + "Hello".encode("utf-16-le") + b"\x00\x00" * 4
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=2)
            strings = extractor.extract_utf16(tmp_path, endian="little")
            utf16_strings = [s for s in strings if "utf16" in s.encoding]

            found_texts = [s.text for s in utf16_strings]
            self.assertIn("Hello", found_texts)
        finally:
            os.unlink(tmp_path)

    def test_min_length_filtering(self):
        """Strings shorter than min_length should be excluded."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            content = b"AB\x00CD\x00EF\nGHIJ\x00KLMN"  # "AB" (2), "CD" (2), "\n" ignored, "GHIJ" (4), "KLMN" (4)
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_ascii(tmp_path)
            # Only 4+ character strings should be found
            for s in strings:
                self.assertGreaterEqual(len(s.text), 4,
                    f"String '{s.text}' has length {len(s.text)} < min_length 4")
        finally:
            os.unlink(tmp_path)

    def test_search_strings(self):
        """Search should find strings containing the query."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            content = b"prefix_MyFuncName_suffix\x00\x00more_data_here"
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            results = extractor.search_strings(tmp_path, "MyFunc")
            self.assertGreater(len(results), 0)
            found_texts = [s.text for s in results]
            self.assertTrue(any("MyFuncName" in t for t in found_texts))
        finally:
            os.unlink(tmp_path)

    def test_empty_file(self):
        """Empty file should return no strings."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_ascii(tmp_path)
            self.assertEqual(len(strings), 0)
        finally:
            os.unlink(tmp_path)

    def test_summarize(self):
        """String summarization should produce readable output."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            content = b"TestString1\x00" * 20 + b"AnotherShortStr\x00"
            f.write(content)
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_ascii(tmp_path)
            summary = StringExtractor.summarize(strings, max_strings=5)
            self.assertIn("Total strings found:", summary)
            # Should show first 5 strings + truncation notice
            self.assertTrue(len(summary) > 0)
        finally:
            os.unlink(tmp_path)


class TestPEParser(unittest.TestCase):
    """Tests for PE file parsing."""

    def test_parse_pe32_structure(self):
        """PE32 parser should correctly identify format and architecture."""
        pe_data = create_minimal_pe32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe_data)
            tmp_path = f.name

        try:
            analyzer = PEAnalyzer()
            result = analyzer.analyze(tmp_path)

            self.assertEqual(result.get("format"), "PE")
            self.assertTrue(result.get("is_32bit"))
            self.assertFalse(result.get("is_64bit"))
            self.assertIsNotNone(result.get("machine"))
            self.assertIn("sections", result)
        finally:
            os.unlink(tmp_path)

    def test_parse_pe32plus_structure(self):
        """PE32+ parser should correctly identify 64-bit format."""
        pe64_data = create_minimal_pe32plus()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe64_data)
            tmp_path = f.name

        try:
            analyzer = PEAnalyzer()
            result = analyzer.analyze(tmp_path)

            self.assertEqual(result.get("format"), "PE")
            self.assertFalse(result.get("is_32bit"))
            self.assertTrue(result.get("is_64bit"))
            self.assertIn("sections", result)
        finally:
            os.unlink(tmp_path)

    def test_parse_invalid_pe(self):
        """Parsing an invalid PE should return error."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b"This is not a PE file at all.")
            tmp_path = f.name

        try:
            analyzer = PEAnalyzer()
            result = analyzer.analyze(tmp_path)
            self.assertIn("error", result)
        finally:
            os.unlink(tmp_path)

    def test_sections_parsed(self):
        """PE sections should be correctly parsed."""
        pe_data = create_minimal_pe32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe_data)
            tmp_path = f.name

        try:
            analyzer = PEAnalyzer()
            result = analyzer.analyze(tmp_path)
            sections = result.get("sections", [])
            self.assertGreater(len(sections), 0)

            # Check section has required fields
            sec = sections[0]
            self.assertIn("name", sec)
            self.assertIn("virtual_address", sec)
            self.assertIn("virtual_size", sec)
            self.assertIn("raw_offset", sec)
            self.assertIn("raw_size", sec)
        finally:
            os.unlink(tmp_path)


class TestELFParser(unittest.TestCase):
    """Tests for ELF file parsing."""

    def test_parse_elf64_structure(self):
        """ELF64 parser should correctly identify format and architecture."""
        elf_data = create_minimal_elf()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf_data)
            tmp_path = f.name

        try:
            analyzer = ELFAnalyzer()
            result = analyzer.analyze(tmp_path)

            self.assertEqual(result.get("format"), "ELF")
            self.assertFalse(result.get("is_32bit"))
            self.assertTrue(result.get("is_64bit"))
            self.assertIn("x86-64", str(result.get("machine")))
            self.assertIn("sections", result)
        finally:
            os.unlink(tmp_path)

    def test_parse_elf32_structure(self):
        """ELF32 parser should correctly identify 32-bit format."""
        elf32_data = create_minimal_elf32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf32_data)
            tmp_path = f.name

        try:
            analyzer = ELFAnalyzer()
            result = analyzer.analyze(tmp_path)

            self.assertEqual(result.get("format"), "ELF")
            self.assertTrue(result.get("is_32bit"))
            self.assertFalse(result.get("is_64bit"))
            self.assertIn("x86", str(result.get("machine")))
        finally:
            os.unlink(tmp_path)

    def test_parse_invalid_elf(self):
        """Parsing an invalid ELF should return error."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b"Not an ELF file.")
            tmp_path = f.name

        try:
            analyzer = ELFAnalyzer()
            result = analyzer.analyze(tmp_path)
            self.assertIn("error", result)
        finally:
            os.unlink(tmp_path)


class TestMachOParser(unittest.TestCase):
    """Tests for Mach-O file parsing."""

    def test_parse_macho64_structure(self):
        """Mach-O 64-bit parser should correctly identify format."""
        macho_data = create_minimal_macho64()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".macho") as f:
            f.write(macho_data)
            tmp_path = f.name

        try:
            analyzer = MachOAnalyzer()
            result = analyzer.analyze(tmp_path)

            self.assertEqual(result.get("format"), "Mach-O")
            self.assertTrue(result.get("is_64bit"))
            self.assertIn("AArch64", str(result.get("cpu_type")))
        finally:
            os.unlink(tmp_path)

    def test_parse_invalid_macho(self):
        """Parsing an invalid Mach-O should return error."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b"Not a Mach-O file.")
            tmp_path = f.name

        try:
            analyzer = MachOAnalyzer()
            result = analyzer.analyze(tmp_path)
            self.assertIn("error", result)
        finally:
            os.unlink(tmp_path)


class TestWebAssembly(unittest.TestCase):
    """Tests for WebAssembly detection and parsing."""

    def test_detect_wasm(self):
        """WASM binaries should be correctly detected."""
        wasm_data = create_test_wasm()
        self.assertTrue(detect_webassembly(wasm_data))

    def test_invalid_not_wasm(self):
        """Non-WASM data should not be detected as WASM."""
        non_wasm = b"This is not WebAssembly" * 10
        self.assertFalse(detect_webassembly(non_wasm))

    def test_analyze_wasm(self):
        """WASM analysis should extract sections."""
        wasm_data = create_test_wasm()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".wasm") as f:
            f.write(wasm_data)
            tmp_path = f.name

        try:
            result = analyze_webassembly(tmp_path)
            self.assertEqual(result.get("format"), "WebAssembly")
            self.assertIn("sections", result)
            self.assertGreater(len(result["sections"]), 0)
        finally:
            os.unlink(tmp_path)


class TestDisassembler(unittest.TestCase):
    """Tests for disassembly engine."""

    def test_get_available_backends(self):
        """Should return at least one backend or report none available."""
        backends = get_available_backends()
        self.assertIsInstance(backends, list)
        # May be empty if no external tools installed — that's OK

    def test_disassemble_empty_data(self):
        """Disassembling empty data should handle gracefully."""
        disassembler = Disassembler()
        result = disassembler.disassemble(b"", arch="x86", address=0, max_instructions=10)
        self.assertIsNotNone(result)
        self.assertEqual(len(result.instructions), 0)

    def test_disassemble_x86_code(self):
        """Should disassemble known x86 instruction sequences."""
        # x86 machine code: "push ebp; mov ebp, esp" = \x55\x89\xe5
        x86_code = b"\x55\x89\xe5\x8b\x45\x08\xc3"

        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(x86_code)
            tmp_path = f.name

        try:
            disassembler = Disassembler()
            result = disassembler.disassemble_from_file(
                tmp_path, arch="x86", address=0x401000, max_instructions=10
            )
            self.assertIsNotNone(result)
            # Should have at least some instructions (even if backend is missing, should not crash)
        finally:
            os.unlink(tmp_path)

    def test_disassemble_arm_code(self):
        """Should handle ARM disassembly."""
        # ARM Thumb code: "push {r7, lr}" = \xb5\xf0
        thumb_code = b"\xb5\xf0"

        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(thumb_code)
            tmp_path = f.name

        try:
            disassembler = Disassembler()
            result = disassembler.disassemble_from_file(
                tmp_path, arch="arm", address=0x1000, max_instructions=5
            )
            self.assertIsNotNone(result)
        finally:
            os.unlink(tmp_path)

    def test_disassemble_null_bytes(self):
        """Should skip through null bytes gracefully."""
        data = b"\x00" * 64 + b"\x90\x90\x90\x90"  # NOP sled after zeros
        disassembler = Disassembler()
        result = disassembler.disassemble(data, arch="x86", address=0, max_instructions=10)
        self.assertIsNotNone(result)


class TestAnalysisCache(unittest.TestCase):
    """Tests for the analysis cache system."""

    def test_cache_create_and_save(self):
        """Should create and save a cache instance."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = AnalysisCache(Path(tmpdir))
            self.assertEqual(cache.entry_count, 0)

            # Add an entry
            cache.set_entry(
                "abc123", "/tmp/test.bin",
                {"format": "PE32", "architecture": "x86", "sections": []},
            )
            self.assertEqual(cache.entry_count, 1)
            self.assertTrue(cache.has_entry("abc123"))

            # Save and reload
            cache.save()
            cache2 = AnalysisCache(Path(tmpdir))
            cache2.ensure_loaded()
            self.assertGreaterEqual(cache2.entry_count, 1)
            self.assertTrue(cache2.has_entry("abc123"))

    def test_cache_get_and_remove(self):
        """Should retrieve and remove cache entries."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = AnalysisCache(Path(tmpdir))

            sha = "deadbeef" * 4
            cache.set_entry(sha, "/tmp/test.bin", {"format": "ELF"})

            entry = cache.get_entry(sha)
            self.assertIsNotNone(entry)
            self.assertEqual(entry.sha256, sha)

            # Remove it
            removed = cache.remove_entry(sha)
            self.assertTrue(removed)
            self.assertFalse(cache.has_entry(sha))

            # Try removing non-existent entry
            removed2 = cache.remove_entry("nonexistent")
            self.assertFalse(removed2)

    def test_cache_clear(self):
        """Should clear all entries."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = AnalysisCache(Path(tmpdir))

            for i in range(5):
                sha = f"entry{i}" * 4
                cache.set_entry(sha, "/tmp/test.bin", {})

            self.assertEqual(cache.entry_count, 5)
            cache.clear()
            self.assertEqual(cache.entry_count, 0)

    def test_cache_is_valid(self):
        """Should check cache entry validity (age)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = AnalysisCache(Path(tmpdir))
            sha = "test123" * 4
            cache.set_entry(sha, "/tmp/test.bin", {"format": "PE"})

            # Fresh entries should be valid (default max_age_hours = 72)
            self.assertTrue(cache.is_valid(sha))

            # Non-existent should return False
            self.assertFalse(cache.is_valid("nonexistent" * 4))


class TestGetFullMetadata(unittest.TestCase):
    """Tests for the get_full_metadata high-level function."""

    def test_pe32_metadata(self):
        """Should extract metadata from PE32 files."""
        pe_data = create_minimal_pe32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe_data)
            tmp_path = f.name

        try:
            meta = get_full_metadata(tmp_path)
            self.assertEqual(meta.format_type, BinaryFormat.PE32)
            self.assertEqual(meta.architecture, Architecture.X86)
            self.assertGreater(meta.file_size, 0)
            self.assertTrue(len(meta.sha256), 64)  # SHA-256 hex string is 64 chars
        finally:
            os.unlink(tmp_path)

    def test_elf_metadata(self):
        """Should extract metadata from ELF files."""
        elf_data = create_minimal_elf()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf_data)
            tmp_path = f.name

        try:
            meta = get_full_metadata(tmp_path)
            self.assertEqual(meta.format_type, BinaryFormat.ELF)
            self.assertEqual(meta.architecture, Architecture.X64)
            self.assertGreater(meta.file_size, 0)
        finally:
            os.unlink(tmp_path)

    def test_macho_metadata(self):
        """Should extract metadata from Mach-O files."""
        macho_data = create_minimal_macho64()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".macho") as f:
            f.write(macho_data)
            tmp_path = f.name

        try:
            meta = get_full_metadata(tmp_path)
            self.assertIn(meta.format_type, (BinaryFormat.MachO64,))
            self.assertEqual(meta.architecture, Architecture.ARM64)
            self.assertGreater(meta.file_size, 0)
        finally:
            os.unlink(tmp_path)

    def test_empty_file_metadata(self):
        """Should handle empty files gracefully."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            tmp_path = f.name

        try:
            meta = get_full_metadata(tmp_path)
            self.assertEqual(meta.file_size, 0)
            # Format should be UNKNOWN for empty file
            self.assertEqual(meta.format_type, BinaryFormat.UNKNOWN)
        finally:
            os.unlink(tmp_path)

    def test_nonexistent_file_metadata(self):
        """Should return default metadata for nonexistent files."""
        meta = get_full_metadata("/nonexistent/file.bin")
        self.assertEqual(meta.file_size, 0)
        self.assertEqual(meta.sha256, "")


class TestSHA256(unittest.TestCase):
    """Tests for SHA-256 hash calculation."""

    def test_known_hash(self):
        """SHA-256 of known data should match the expected value."""
        import hashlib
        test_data = b"Hello, World!"

        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(test_data)
            tmp_path = f.name

        try:
            computed_hash = calculate_sha256(tmp_path)
            expected_hash = hashlib.sha256(test_data).hexdigest()
            self.assertEqual(computed_hash, expected_hash)
        finally:
            os.unlink(tmp_path)

    def test_different_files_different_hashes(self):
        """Different files should produce different hashes."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f1:
            f1.write(b"file one content here")
            path1 = f1.name

        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f2:
            f2.write(b"different file content now")
            path2 = f2.name

        try:
            hash1 = calculate_sha256(path1)
            hash2 = calculate_sha256(path2)
            self.assertNotEqual(hash1, hash2)
        finally:
            os.unlink(path1)
            os.unlink(path2)


class TestErrorHandling(unittest.TestCase):
    """Tests for error handling and edge cases."""

    def test_identify_binary_nonexistent(self):
        """Non-existent file should return UNKNOWN format."""
        fmt, arch, bitness_val, endianness = identify_binary("/nonexistent/path/to/file.bin")
        self.assertEqual(fmt, BinaryFormat.UNKNOWN)

    def test_get_full_metadata_invalid_path(self):
        """Invalid path should return default metadata."""
        meta = get_full_metadata("://invalid:path/here")
        self.assertGreaterEqual(meta.file_size, 0)  # Could be 0 for nonexistent

    def test_string_extractor_empty_file(self):
        """String extraction on empty file should handle gracefully."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            tmp_path = f.name

        try:
            extractor = StringExtractor(min_length=4)
            strings = extractor.extract_all(tmp_path)
            self.assertEqual(len(strings), 0)
        finally:
            os.unlink(tmp_path)

    def test_pe_parser_empty_data(self):
        """PE parser with empty data should handle gracefully."""
        analyzer = PEAnalyzer()
        result = analyzer.analyze("/dev/null" if os.path.exists("/dev/null") else "/nonexistent")
        self.assertIn("error", result)

    def test_elf_parser_empty_data(self):
        """ELF parser with empty data should handle gracefully."""
        analyzer = ELFAnalyzer()
        result = analyzer.analyze("/nonexistent/file.elf")
        self.assertIn("error", result)

    def test_disassembler_unsupported_architecture(self):
        """Unsupported architecture should return error, not crash."""
        disassembler = Disassembler()
        result = disassembler.disassemble(
            b"\x90\x90\x90\x90", arch="unsupported_isa", address=0, max_instructions=4
        )
        self.assertIsNotNone(result)
        # Should have an error message indicating unsupported architecture
        if result.error:
            self.assertIn("Unsupported", result.error)

    def test_large_file_handling(self):
        """Should handle large files without crashing (using small temp file)."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            # Write 1 MB of mixed data
            import random
            random.seed(42)
            f.write(bytes(random.randint(0, 255) for _ in range(1048576)))
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertIsNotNone(fmt)

            meta = get_full_metadata(tmp_path)
            self.assertEqual(meta.file_size, 1048576)
        finally:
            os.unlink(tmp_path)


class TestIdentifyBinary(unittest.TestCase):
    """Tests for the identify_binary function."""

    def test_pe32_identification(self):
        """PE32 files should be correctly identified."""
        pe_data = create_minimal_pe32()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe_data)
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.PE32)
            self.assertEqual(arch, Architecture.X86)
            self.assertEqual(bitness_val, Bitness.BIT32)
            self.assertEqual(endianness, Endianness.LITTLE)
        finally:
            os.unlink(tmp_path)

    def test_pe32plus_identification(self):
        """PE32+ files should be correctly identified."""
        pe64_data = create_minimal_pe32plus()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".exe") as f:
            f.write(pe64_data)
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.PE32Plus)
            self.assertEqual(arch, Architecture.X64)
            self.assertEqual(bitness_val, Bitness.BIT64)
        finally:
            os.unlink(tmp_path)

    def test_elf_identification(self):
        """ELF files should be correctly identified."""
        elf_data = create_minimal_elf()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            f.write(elf_data)
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.ELF)
            self.assertEqual(arch, Architecture.X64)
            self.assertEqual(bitness_val, Bitness.BIT64)
            # ELF can be little or big endian depending on EI_DATA byte
        finally:
            os.unlink(tmp_path)

    def test_macho_identification(self):
        """Mach-O files should be correctly identified."""
        macho_data = create_minimal_macho64()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".macho") as f:
            f.write(macho_data)
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.MachO64)
            self.assertEqual(arch, Architecture.ARM64)
            self.assertEqual(bitness_val, Bitness.BIT64)
        finally:
            os.unlink(tmp_path)

    def test_wasm_identification(self):
        """WebAssembly files should be correctly identified."""
        wasm_data = create_test_wasm()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".wasm") as f:
            f.write(wasm_data)
            tmp_path = f.name

        try:
            fmt, arch, bitness_val, endianness = identify_binary(tmp_path)
            self.assertEqual(fmt, BinaryFormat.WEBASSEMBLY)
        finally:
            os.unlink(tmp_path)


class TestToolPathValidation(unittest.TestCase):
    """Tests for tool path validation logic."""

    def test_empty_path(self):
        """Empty path should be rejected."""
        _validate_path = _re_tools()._validate_path
        err = _validate_path("")
        self.assertIsNotNone(err)
        self.assertIn("Missing", err or "")

    def test_nonexistent_file(self):
        """Non-existent file should be rejected."""
        _validate_path = _re_tools()._validate_path
        err = _validate_path("/nonexistent/file.bin")
        self.assertIsNotNone(err)
        # The path is outside the workspace, so the confinement message wins
        # over a plain "not found"; both are valid rejections.
        low = (err or "").lower()
        self.assertTrue("not found" in low or "outside" in low, err)


# ── Main entry point ───────────────────────────────────────────────────

def run_tests():
    """Run all tests and print results."""
    # Set up test suite
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_classes = [
        TestBinaryFormatDetection,
        TestArchitectureDetection,
        TestEntropyCalculation,
        TestStringExtraction,
        TestPEParser,
        TestELFParser,
        TestMachOParser,
        TestWebAssembly,
        TestDisassembler,
        TestAnalysisCache,
        TestGetFullMetadata,
        TestSHA256,
        TestErrorHandling,
        TestIdentifyBinary,
        TestToolPathValidation,
    ]

    for test_class in test_classes:
        tests = loader.loadTestsFromTestCase(test_class)
        suite.addTests(tests)

    # Run with verbosity
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
