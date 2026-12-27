"""Disassembly engine for the reverse engineering toolkit.

Provides instruction disassembly using multiple backends with
architecture detection and fallback support.
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


logger = logging.getLogger(__name__)


# ── Instruction representation ────────────────────────────────────────

class OperandType(Enum):
    """Types of assembly operands."""
    REGISTER = "register"
    IMMEDIATE = "immediate"
    MEMORY = "memory"
    FLAG = "flag"
    UNKNOWN = "unknown"


@dataclass
class Instruction:
    """A single disassembled instruction."""
    address: int
    mnemonic: str
    operands: List[str]
    raw_bytes: bytes
    size: int
    architecture: str = ""
    syntax: str = "intel"  # intel or att

    def to_dict(self) -> Dict[str, Any]:
        return {
            "address": hex(self.address),
            "mnemonic": self.mnemonic,
            "operands": self.operands,
            "raw_bytes": self.raw_bytes.hex(),
            "size": self.size,
            "architecture": self.architecture,
            "syntax": self.syntax,
        }


@dataclass
class DisassemblyResult:
    """Complete disassembly result for a region."""
    start_address: int
    instructions: List[Instruction] = field(default_factory=list)
    architecture: str = ""
    bitness: str = ""
    syntax: str = "intel"
    truncated: bool = False
    error: Optional[str] = None
    bytes_scanned: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_address": hex(self.start_address),
            "architecture": self.architecture or "unknown",
            "bitness": self.bitness or "unknown",
            "syntax": self.syntax,
            "instruction_count": len(self.instructions),
            "truncated": self.truncated,
            "error": self.error,
            "bytes_scanned": self.bytes_scanned,
            "instructions": [inst.to_dict() for inst in self.instructions[:100]],  # Limit output
        }

    def format_text(self) -> str:
        """Format instructions as human-readable assembly text."""
        lines = []
        for i, inst in enumerate(self.instructions):
            if self.syntax == "intel":
                line = f"    {hex(inst.address)}:  {' '.join(inst.raw_bytes.hex() for _ in range(1))}  {inst.mnemonic}"
                if inst.operands:
                    line += f"  {', '.join(inst.operands)}"
            else:
                # AT&T syntax (operands reversed)
                line = f"    {hex(inst.address)}:  {inst.mnemonic}"
                if inst.operands:
                    line += f"  <{', '.join(inst.operands)}>"

            lines.append(line)

        result = "\n".join(lines)
        if self.truncated:
            remaining = len(self.instructions) - 100
            result += f"\n... ({remaining} more instructions truncated)"
        return result


# ── Backend detection ─────────────────────────────────────────────────

def get_available_backends() -> List[str]:
    """Return list of available disassembly backends."""
    backends = []
    try:
        import capstone
        backends.append("capstone")
    except ImportError:
        pass

    # Check for radare2/rizin in PATH
    import shutil
    if shutil.which("r2") or shutil.which("rizin"):
        backends.append("radare2")

    return backends


# ── Capstone backend (preferred) ───────────────────────────────────────

class _CapstoneBackend:
    """Wrapper around the Capstone disassembler engine."""

    # Map from our architecture names to capstone constants
    ARCH_MAP = {
        "x86": ("cs_arch.CS_ARCH_X86", "cs_mode.CS_MODE_32"),
        "x64": ("cs_arch.CS_ARCH_X86", "cs_mode.CS_MODE_64"),
        "arm": ("cs_arch.CS_ARCH_ARM", "cs_mode.CS_MODE_ARM"),
        "arm64": ("cs_arch.CS_ARCH_ARM64", "cs_mode.CS_MODE_ARM"),
        "mips": ("cs_arch.CS_ARCH_MIPS", "cs_mode.CS_MODE_32"),
        "ppc": ("cs_arch.CS_ARCH_POWERPC", "cs_mode.CS_MODE_BIG_ENDIAN"),
    }

    def __init__(self):
        try:
            import capstone as cs_mod
            self._capstone = cs_mod
            self._available = True
        except ImportError:
            self._capstone = None
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def disassemble(
        self,
        data: bytes,
        arch: str,
        address: int,
        mode: Optional[str] = None,
        max_instructions: int = 500,
        syntax: str = "intel",
    ) -> DisassemblyResult:
        """Disassemble binary data using Capstone."""
        if not self._available:
            return DisassemblyResult(
                start_address=address,
                error="Capstone backend is not available. Install with: pip install capstone",
                bytes_scanned=len(data),
                architecture=arch,
            )

        try:
            # Determine arch and mode
            if arch in ("x86", "x64"):
                cs_arch = self._capstone.CS_ARCH_X86
                if mode == "64" or arch == "x64":
                    cs_mode = self._capstone.CS_MODE_64
                else:
                    cs_mode = self._capstone.CS_MODE_32
            elif arch in ("arm",):
                cs_arch = self._capstone.CS_ARCH_ARM
                cs_mode = self._capstone.CS_MODE_ARM
            elif arch in ("arm64", "aarch64"):
                cs_arch = self._capstone.CS_ARCH_ARM64
                cs_mode = 0
            elif arch in ("mips",):
                cs_arch = self._capstone.CS_ARCH_MIPS
                cs_mode = self._capstone.CS_MODE_32
            elif arch in ("ppc", "powerpc"):
                cs_arch = self._capstone.CS_ARCH_POWERPC
                cs_mode = 0
            else:
                return DisassemblyResult(
                    start_address=address,
                    error=f"Unsupported architecture for Capstone: {arch}",
                    bytes_scanned=len(data),
                    architecture=arch,
                )

            # Syntax mode
            cs_syntax = self._capstone.CS_OPT_SYNTAX_INTEL if syntax == "intel" else self._capstone.CS_OPT_SYNTAX_ATT

            # Create disassembler
            md = self._capstone.Cs(cs_arch, cs_mode)
            md.syntax = cs_syntax

            instructions = []
            count = 0
            offset = 0

            while offset < len(data) and count < max_instructions:
                try:
                    inst = md.disasm(data[offset:], address + offset)
                    for instr in inst:
                        if count >= max_instructions:
                            break

                        operands = []
                        for op_data in list(instr.operands):  # Convert to list to avoid iterator issues
                            if op_data.type == self._capstone.X86_OP_REG:
                                operands.append(instr.reg_name(op_data.val))
                            elif op_data.type == self._capstone.X86_OP_IMM:
                                val = op_data.val
                                if isinstance(val, int) and val > 0x7FFFFFFF:
                                    val = val - (1 << 64)
                                operands.append(hex(val))
                            elif op_data.type == self._capstone.X86_OP_MEM:
                                seg = instr.reg_name(op_data.mem.segment) or ""
                                base = instr.reg_name(op_data.mem.base) or ""
                                disp = op_data.mem.disp if op_data.mem.disp else ""
                                mem_str = f"[{seg}:{base}"
                                if op_data.mem.index:
                                    mem_str += f",{instr.reg_name(op_data.mem.index)}"
                                if op_data.mem.scale:
                                    mem_str += f",,{op_data.mem.scale}"
                                if disp:
                                    mem_str += f",{disp}"
                                mem_str += "]"
                                operands.append(mem_str)

                        instructions.append(Instruction(
                            address=instr.address,
                            mnemonic=instr.mnemonic,
                            operands=operands,
                            raw_bytes=bytes(instr.bytes),
                            size=instr.size,
                            architecture=arch,
                            syntax=syntax,
                        ))
                        count += 1

                except self._capstone.CsError:
                    # Skip invalid instruction and continue
                    pass

                offset += 1 if offset < len(data) else 0
                if not instructions or (offset > 0 and data[offset - 1] == 0):
                    # Heuristic: skip null bytes to avoid garbage disassembly
                    null_count = 0
                    for i in range(offset, min(offset + 256, len(data))):
                        if data[i] == 0:
                            null_count += 1
                        else:
                            break
                    if null_count > 8 and count < max_instructions - 10:
                        offset += null_count
                        continue

            truncated = len(data) - offset > 0 or count >= max_instructions

            return DisassemblyResult(
                start_address=address,
                instructions=instructions,
                architecture=f"x86" if arch in ("x86", "x64") else arch,
                bitness="64" if cs_mode == self._capstone.CS_MODE_64 else "32",
                syntax=syntax,
                truncated=truncated,
                bytes_scanned=len(data),
            )

        except Exception as e:
            return DisassemblyResult(
                start_address=address,
                error=f"Capstone disassembly failed: {e}",
                architecture=arch,
                bytes_scanned=len(data),
            )


# ── Radare2 backend (fallback) ────────────────────────────────────────

class _Radare2Backend:
    """Wrapper for radare2 / rizin command-line disassembly."""

    def __init__(self):
        self._available = False
        import shutil
        if shutil.which("r2") or shutil.which("rizin"):
            self._backend_name = "rizin" if shutil.which("rizin") else "r2"
            self._available = True

    @property
    def available(self) -> bool:
        return self._available

    def disassemble(
        self,
        data: bytes,
        arch: str,
        address: int,
        max_instructions: int = 500,
        syntax: str = "intel",
        **kwargs,
    ) -> DisassemblyResult:
        """Disassemble using radare2/rizin from a temporary file."""
        if not self._available:
            return DisassemblyResult(
                start_address=address,
                error="radare2/rizin is not installed or not in PATH",
                bytes_scanned=len(data),
                architecture=arch,
            )

        try:
            import tempfile
            import subprocess

            with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tmp:
                tmp.write(data)
                tmp_path = tmp.name

            # Determine architecture flag for radare2
            arch_map = {
                "x86": "x86",
                "x64": "x86",
                "arm": "arm",
                "arm64": "arm",
                "mips": "mips",
                "ppc": "powerpc",
            }
            r2_arch = arch_map.get(arch, arch)

            # Use radare2 in non-interactive mode
            backend = self._backend_name
            args = [
                backend, "-qc",
                f"aaa; s {hex(address)}; pd {max_instructions}; q",
                tmp_path,
            ]

            result = subprocess.run(
                args, capture_output=True, timeout=30, text=False
            )

            stdout = result.stdout.decode("utf-8", errors="replace") if result.stdout else ""
            stderr = result.stderr.decode("utf-8", errors="replace") if result.stderr else ""

            # Parse radare2 output - format: "    0xADDRESS mnemonic operands"
            instructions = []
            for line in stdout.strip().split("\n"):
                line = line.strip()
                if not line or line.startswith(";"):
                    continue

                parts = line.split(None, 1)
                if len(parts) < 2:
                    continue

                try:
                    addr = int(parts[0], 16)
                    rest = parts[1]
                    # Split mnemonic and operands
                    mnem_parts = rest.split(None, 1)
                    mnemonic = mnem_parts[0] if mnem_parts else line
                    operands_str = mnem_parts[1] if len(mnem_parts) > 1 else ""

                    instructions.append(Instruction(
                        address=addr,
                        mnemonic=mnemonic,
                        operands=[o.strip() for o in operands_str.split(",")],
                        raw_bytes=b"",  # Radare2 doesn't easily expose raw bytes via -qc
                        size=0,
                        architecture=arch,
                        syntax=syntax,
                    ))
                except (ValueError, IndexError):
                    continue

            return DisassemblyResult(
                start_address=address,
                instructions=instructions,
                architecture=arch,
                truncated=len(instructions) >= max_instructions,
                bytes_scanned=len(data),
            )

        except subprocess.TimeoutExpired:
            return DisassemblyResult(
                start_address=address,
                error="radare2 disassembly timed out",
                architecture=arch,
                bytes_scanned=len(data),
            )
        except Exception as e:
            return DisassemblyResult(
                start_address=address,
                error=f"radare2 disassembly failed: {e}",
                architecture=arch,
                bytes_scanned=len(data),
            )


# ── Main disassembler class ───────────────────────────────────────────

class Disassembler:
    """Unified disassembler with multiple backend support."""

    def __init__(self):
        self._capstone_backend = _CapstoneBackend()
        self._radare2_backend = _Radare2Backend()
        logger.info("Disassembly backends available: %s", self.get_available_backends())

    def get_available_backends(self) -> List[str]:
        """Return list of currently available backends."""
        backends = []
        if self._capstone_backend.available:
            backends.append("capstone")
        if self._radare2_backend.available:
            backends.append("radare2")
        return backends

    def disassemble(
        self,
        data: bytes,
        arch: str = "x86",
        address: int = 0,
        max_instructions: int = 500,
        syntax: str = "intel",
        backend: Optional[str] = None,
    ) -> DisassemblyResult:
        """Disassemble binary data.

        Args:
            data: Binary data to disassemble.
            arch: Architecture (x86, x64, arm, arm64, mips, ppc).
            address: Start address for the disassembly.
            max_instructions: Maximum instructions to return.
            syntax: "intel" or "att" (AT&T) syntax.
            backend: Force a specific backend ("capstone", "radare2").

        Returns:
            DisassemblyResult with structured instruction data.
        """
        # Determine available backends in priority order
        if backend:
            candidates = [backend]
        else:
            candidates = []
            if self._capstone_backend.available:
                candidates.append("capstone")
            if self._radare2_backend.available:
                candidates.append("radare2")

        last_error = None
        for bname in candidates:
            try:
                if bname == "capstone":
                    result = self._capstone_backend.disassemble(
                        data, arch, address, max_instructions=max_instructions, syntax=syntax
                    )
                elif bname == "radare2":
                    result = self._radare2_backend.disassemble(
                        data, arch, address, max_instructions=max_instructions, syntax=syntax
                    )
                else:
                    continue

                if not result.error:
                    return result
                last_error = result.error
            except Exception as e:
                last_error = str(e)

        # All backends failed — or none could even try (no backend installed,
        # or an explicitly requested backend name is unknown). Report the
        # architecture so callers can tell "unsupported" from "broken backend".
        if last_error:
            message = f"All disassembly backends failed. Last error: {last_error}"
        else:
            message = (
                f"Unsupported architecture '{arch}' or no disassembly backend "
                "is installed (pip install capstone)"
            )
        return DisassemblyResult(
            start_address=address,
            error=message,
            architecture=arch,
            bytes_scanned=len(data),
        )

    def disassemble_from_file(
        self,
        path: str,
        offset: int = 0,
        length: Optional[int] = None,
        arch: str = "x86",
        address: int = 0,
        max_instructions: int = 500,
        syntax: str = "intel",
    ) -> DisassemblyResult:
        """Disassemble a region from a binary file.

        Args:
            path: Path to the binary file.
            offset: Byte offset into the file.
            length: Number of bytes to disassemble (None for auto).
            arch: Target architecture.
            address: Virtual address to use as base.
            max_instructions: Maximum instructions to return.
            syntax: Intel or AT&T syntax.

        Returns:
            DisassemblyResult with structured instruction data.
        """
        try:
            with open(path, "rb") as f:
                if offset > 0:
                    f.seek(offset)
                read_len = length or min(65536, max(4096, max_instructions * 16))
                data = f.read(read_len)

            if not data:
                return DisassemblyResult(
                    start_address=address,
                    error="Empty file or unable to read data",
                    architecture=arch,
                )

            # Auto-detect length based on max_instructions heuristic
            if length is None:
                min_bytes = max_instructions * 2  # Minimum expected instruction size
                data_for_scan = data[:min(min_bytes + 16384, len(data))]
                null_run = 0
                for b in data_for_scan:
                    if b == 0:
                        null_run += 1
                        if null_run > 64:  # Large null region — stop scanning
                            break
                    else:
                        null_run = 0

                effective_len = min(len(data), min_bytes + max(null_run * 2, 256))
            else:
                effective_len = length

            return self.disassemble(
                data[:effective_len],
                arch=arch,
                address=address,
                max_instructions=max_instructions,
                syntax=syntax,
            )

        except (OSError, IOError) as e:
            return DisassemblyResult(
                start_address=address,
                error=f"Failed to read file: {e}",
                architecture=arch,
                bytes_scanned=0,
            )


# ── Architecture detection helper ─────────────────────────────────────

def detect_disasm_architecture(fmt_name: str) -> str:
    """Suggest disassembly architecture based on binary format.

    Args:
        fmt_name: Format name from BinaryFormat enum (e.g., "PE32", "ELF").

    Returns:
        Architecture string suitable for the disassembler.
    """
    # This is a simplified mapping — full implementation would use
    # the architecture detected during binary identification
    return "x86"  # Default fallback; caller should pass explicit arch
