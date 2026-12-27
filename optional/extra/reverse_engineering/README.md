# Reverse Engineering Toolkit — Kerniq Plugin

Comprehensive reverse engineering toolkit for analyzing executable files, binary formats, libraries, firmware, and compiled artifacts. Designed to work with Kerniq's AI agents, providing structured, LLM-friendly output for all analysis operations.

## Overview

This plugin transforms opaque binary files into structured information including:
- **Format identification** (PE, ELF, Mach-O, COFF, WebAssembly, etc.)
- **Metadata extraction** (SHA-256, headers, sections, segments)
- **String extraction** (ASCII, UTF-8, UTF-16)
- **Import/export table analysis**
- **Disassembly** (x86/x64, ARM/ARM64, MIPS, PowerPC via Capstone/radare2)
- **Function enumeration** and basic decompilation support (via Ghidra)
- **Cross-reference analysis** and call graph generation
- **Pattern search** within binaries

## Installation

### 1. Clone or copy the plugin into your Kerniq plugins directory

```bash
# From this repository:
cp -r reverse_engineering /path/to/kerniq/plugins/

# Or from the GitHub repo:
kerniq plugins install owner/repo --filter reverse_engineering
```

### 2. Restart Kerniq

The plugin is discovered automatically on startup. Verify with:
```bash
kerniq plugins list
```

### 3. Install optional dependencies

#### Core dependency (recommended)

Capstone disassembler engine — required for actual instruction disassembly:

```bash
pip install capstone
```

Without Capstone, the plugin still works but disassembly falls back to radare2 or returns empty results.

#### Optional engines

| Engine | Purpose | Installation |
|--------|---------|-------------|
| **Capstone** | Instruction disassembly (primary) | `pip install capstone` |
| **Ghidra** | Decompilation, advanced analysis | Download from [ghidra-sa.nsa.gov](https://ghidra-sa.nsa.gov/) |
| **radare2 / rizin** | Fallback disassembly engine | `pip install r2pipe` or system package manager |
| **LIEF** | Advanced PE/ELF/Mach-O parsing | `pip install lief` (future integration) |

## Configuration

Configure the plugin through Kerniq's settings UI or CLI:

### Plugin Settings

| Setting | Type | Default | Description |
|---------|------|---------|-------------|
| `ghidra_path` | String | `""` | Path to Ghidra installation directory. Required for decompilation. |
| `radare2_path` | String | `""` | Path to radare2/rizin executable. Used as fallback disassembler. |
| `yara_path` | String | `""` | Path to YARA executable. Used for pattern matching. |
| `max_string_length` | Integer | 10485760 (10 MB) | Maximum bytes scanned for strings. |
| `max_disassembly_instructions` | Integer | 500 | Maximum instructions per disassembly call. |
| `cache_analysis_results` | Boolean | `true` | Cache results by SHA-256 to avoid repeated analysis. |

### Set via CLI

```bash
# Set Ghidra path
kerniq plugins set reverse_engineering ghidra_path "/opt/ghidra"

# View all settings
kerniq plugins show reverse_engineering

# Validate configuration
kerniq plugins validate
```

## Supported File Formats

### Windows Executables
| Format | Extension | Support Level |
|--------|-----------|---------------|
| PE32 (32-bit) | .exe, .dll, .sys, .ocx | Full headers, sections, imports, exports |
| PE32+ (64-bit) | .exe, .dll, .sys, .ocx | Full headers, sections, imports, exports |

### Linux / Unix Executables
| Format | Extension | Support Level |
|--------|-----------|---------------|
| ELF executable | Binary | Full headers, segments, sections, symbols |
| Shared object | .so | Full dynamic symbol table analysis |
| Static library | .a | Archive structure detection |
| Object file | .o | COFF/ELF object header parsing |

### macOS / iOS
| Format | Extension | Support Level |
|--------|-----------|---------------|
| Mach-O 64-bit | Binary, .dylib, .framework | Headers, load commands, segments |
| Mach-O 32-bit | Binary | Headers, basic load command parsing |

### Other Formats
| Format | Detection | Notes |
|--------|-----------|-------|
| WebAssembly (.wasm) | Full detection and section parsing | Magic + version verification |
| Intel HEX (.hex) | Heuristic detection based on colon-prefixed lines | Readable format, no binary analysis needed |
| Motorola S-record (.srec/.s19) | Heuristic checksum validation | Historical firmware format |
| Static library archives | `!<arch>\n` magic byte | Archive structure parsing |
| COFF (raw) | Machine type + PE signature detection | Object files without MZ header |
| Raw binaries / firmware | High entropy + code pattern heuristics | Best-effort identification |

## Available Tools

### 1. `binary_identify` — Format Detection

Identifies a file's format, architecture, bitness, and endianness.

**Parameters:**
- `path` (required): Path to the binary file.

**Example:**
```json
{
  "tool_id": "binary_identify",
  "arguments": {
    "path": "./target.exe"
  }
}
```

**Output:**
```json
{
  "format": "PE32Plus",
  "architecture": "x64",
  "bitness": 64,
  "endianness": "little-endian",
  "file_size": 102400,
  "sha256": "a1b2c3d4...",
  "entry_point": "0x1000"
}
```

### 2. `binary_info` — Comprehensive Metadata

Extracts SHA-256 hash, headers, sections, and all available metadata.

**Parameters:**
- `path` (required): Path to the binary file.

### 3. `binary_strings` — String Extraction

Extracts ASCII, UTF-8, and UTF-16 strings with configurable minimum length.

**Parameters:**
- `path` (required)
- `min_length` (optional, default: 4): Minimum string character count
- `max_bytes` (optional, default: entire file up to 64 MB)
- `include_ascii` (optional, default: true)
- `include_utf8` (optional, default: true)
- `include_utf16le` (optional, default: true)
- `search_query` (optional): Filter for specific string content

### 4. `binary_imports` — Import Table Analysis

Extracts imported libraries and function names from PE or ELF binaries.

**Parameters:**
- `path` (required)

### 5. `binary_exports` — Export Table Analysis

Extracts exported symbols, function names, ordinals, and addresses.

**Parameters:**
- `path` (required)

### 6. `binary_sections` — Section/Segment Inspection

Detailed section information including entropy calculations for packed file detection.

**Parameters:**
- `path` (required)

### 7. `binary_disassemble` — Instruction Disassembly

Disassembles binary data using Capstone or radare2 backends.

**Parameters:**
- `path` (required): Path to the binary file
- `start_address` (optional, default: 0): Virtual address for disassembly base
- `offset` (optional, default: -1): File offset alternative to start_address
- `length` (optional): Number of bytes to disassemble
- `max_instructions` (optional, default: 500)
- `architecture` (optional): Override architecture detection ("x86", "x64", "arm", "arm64")
- `syntax` (optional, default: "intel"): Output syntax ("intel" or "att")
- `backend` (optional): Force backend ("capstone", "radare2")

### 8. `binary_functions` — Function Enumeration

Discovers function boundaries from exports, dynamic symbols, and code sections.

**Parameters:**
- `path` (required)
- `max_functions` (optional, default: 200)

### 9. `binary_decompile` — Decompilation to Pseudocode

Decompiles functions using Ghidra's headless analyzer. **Requires Ghidra configuration.**

**Parameters:**
- `path` (required)
- `function_address` (optional): Address of specific function to decompile

### 10. `binary_xrefs` — Cross-reference Analysis

Finds references between functions, data-to-function links, and external API calls.

**Parameters:**
- `path` (required)
- `search_address` (optional): Filter xrefs for a specific address

### 11. `binary_callgraph` — Call Graph Generation

Builds directed graphs of function call relationships from imports/exports/relocations.

**Parameters:**
- `path` (required)
- `function_address` (optional): Focus graph on a specific function
- `max_depth` (optional, default: 3): Maximum recursion depth

### 12. `binary_search` — Binary Pattern Search

Searches for strings, addresses, API names, constants, or raw byte patterns.

**Parameters:**
- `path` (required)
- `search_type` (required): "strings", "address", "api_name", "constant", "pattern"
- `query` (required): Search query matching the type
- `max_results` (optional, default: 50)

### 13. `binary_analyze` — Staged Analysis Workflow

Runs a configurable sequence of analyses in one call.

**Parameters:**
- `path` (required)
- `stages` (optional): Comma-separated list — "identify", "metadata", "sections", "strings", "imports", "exports", "functions"
- `max_string_length` (optional, default: 10 MB)
- `min_string_length` (optional, default: 4)

## Architecture

### Plugin Structure

```
reverse_engineering/
├── manifest.toml          # Plugin registration and configuration schema
├── main.py                # Plugin entry point (PluginImpl class)
├── README.md              # This file
├── core/                  # Core analysis modules
│   ├── __init__.py        # Module exports
│   ├── binary_format.py   # Format detection, architecture identification, entropy
│   ├── pe_parser.py       # PE header parsing (imports, exports, relocations)
│   ├── elf_parser.py      # ELF header parsing (symbols, dynamic linking)
│   ├── macho_parser.py    # Mach-O header and load command parsing
│   ├── string_extractor.py  # ASCII/UTF-8/UTF-16 string extraction
│   ├── disassembler.py     # Multi-backend disassembly engine
│   └── cache.py           # SHA-256 keyed analysis result caching
├── tools/                 # AI agent tool implementations
│   └── __init__.py        # create_tools() factory + all 13 Tool classes
└── tests/                 # Automated test suite
    ├── __init__.py
    └── test_reverse_engineering.py
```

### Core Module Design

Each core module is independently importable and testable:

- **binary_format.py**: Zero-dependency format detection from magic bytes. Detects PE, ELF, Mach-O, COFF, WebAssembly, Intel HEX, Motorola S-record, static archives, firmware images, and raw binaries. Architecture detection via COFF/ELF/Mach-O header parsing. Shannon entropy calculation for packed file detection.

- **pe_parser.py**: Full PE32/PE32+ parser extracting section headers, import directory (IAT), export directory, relocation table, debug info, DLL characteristics, and subsystem information. All RVA-to-offset conversions are performed correctly through section walk.

- **elf_parser.py**: ELF32/ELF64 parser with program header (segment) parsing, section header analysis, dynamic symbol extraction (.dynsym/.dynstr), DT_NEEDED library dependencies, and debug info detection (.debug_* sections).

- **macho_parser.py**: Mach-O 32-bit/64-bit parser including universal/fat binary support, load command parsing (LC_SEGMENT_64, LC_LOAD_DYLIB, LC_MAIN, etc.), section discovery, and dependency extraction.

- **string_extractor.py**: Multi-encoding string extraction with configurable minimum length, deduplication of overlapping strings, entropy-aware output truncation for LLM consumption.

- **disassembler.py**: Unified disassembly interface supporting Capstone (primary) and radare2/rizin (fallback). Handles x86/x64, ARM/ARM64, MIPS, PowerPC with Intel/AT&T syntax support. Null-byte skipping and instruction count limiting built in.

- **cache.py**: JSON-based analysis cache keyed by SHA-256. Stores sections, imports, exports, strings summary, function data, and disassembly regions. Supports stale entry detection (default 72-hour TTL).

### Tool Registration

All tools are registered via the `create_tools(plugin)` factory in `tools/__init__.py`. Kerniq's plugin loader discovers this factory when the plugin is loaded from the `plugins/` directory. The manifest.toml `[tools] expose_to_agent = true` flag makes all tools visible to the AI agent.

## Analysis Workflow

Recommended investigation sequence for any binary:

1. **Identify** → `binary_identify`: What format and architecture?
2. **Metadata** → `binary_info`: File size, SHA-256, entry point, image base
3. **Sections** → `binary_sections`: Layout, permissions, entropy (pack detection)
4. **Strings** → `binary_strings`: Indicators, function names, URLs, paths
5. **Imports** → `binary_imports`: Dependencies, API usage patterns
6. **Exports** → `binary_exports`: Public interface, potential entry points
7. **Functions** → `binary_functions`: Discovered code boundaries
8. **Disassemble** → `binary_disassemble`: Instruction-level analysis at specific addresses
9. **Decompile** → `binary_decompile`: Pseudocode for key functions (requires Ghidra)
10. **Xrefs** → `binary_xrefs`: Cross-reference and call graph analysis
11. **Search** → `binary_search`: Targeted pattern or constant search

For quick overview, use `binary_analyze` with default stages to run all of the above in one call.

## LLM-Friendly Output Design

All tools return structured JSON output optimized for AI agent consumption:

- **Compact summaries**: Large outputs are truncated with explicit "truncated" flags
- **Address-based indexing**: All results include hex addresses and offsets
- **Pagination support**: `max_results`, `max_functions`, `max_instructions` parameters
- **Encoding labels**: Each string result includes its detected encoding type
- **Error propagation**: Failed tools return structured error messages, not crashes

## Testing

Run the automated test suite:

```bash
cd plugins/reverse_engineering
python tests/test_reverse_engineering.py
```

The test suite covers:
- PE32/PE32+ format detection and header parsing
- ELF32/ELF64 format detection and symbol extraction
- Mach-O 64-bit detection and load command parsing
- WebAssembly magic detection and section parsing
- Intel HEX and Motorola S-record detection
- Static library archive detection
- SHA-256 hash calculation verification
- String extraction (ASCII, UTF-8, UTF-16) with min-length filtering
- Entropy calculation (zero entropy for uniform data, ~8.0 for random data)
- Disassembler backend availability and error handling
- Analysis cache create/save/reload operations
- Error handling for empty files, invalid paths, nonexistent files
- Architecture detection for x86, x64, ARM32, ARM64

## Known Limitations

### Without External Dependencies (pure Python)
| Capability | Status | Notes |
|-----------|--------|-------|
| Format identification | ✓ Working | PE, ELF, Mach-O, COFF, WASM, Intel HEX, SREC, archives |
| Metadata extraction | ✓ Working | Full PE/ELF/Mach-O header parsing |
| Section/segment analysis | ✓ Working | With entropy calculation for packed file detection |
| Import/export tables | ✓ Working | PE IAT/EAT and ELF .dynsym/.dynstr parsing |
| String extraction | ✓ Working | ASCII, UTF-8, UTF-16 with min-length filtering |
| Function enumeration | Partial | From export/symbol tables only (no CFG-based discovery) |
| Disassembly | ⚠ Requires Capstone | Without Capstone, returns error message |
| Decompilation | ✗ Requires Ghidra | Headless analyzer integration needed |
| Cross-references | Partial | Based on import/export/relocation data only |
| Call graphs | Partial | Built from imports/exports (not CFG-based) |

### With External Dependencies Installed
| Capability | Status |
|-----------|--------|
| Full instruction disassembly | ✓ Capstone provides x86/x64/ARM/MIPS/ppc |
| Decompilation to pseudocode | ⚠ Ghidra headless required, project creation needed |
| YARA pattern matching | ✗ Not yet integrated (path available) |

### General Limitations
- **No dynamic analysis**: Binaries are never executed automatically for safety
- **Limited CFG-based function discovery**: Without Ghidra's analysis, functions come only from export/symbol tables
- **Mach-O dyld_info parsing incomplete**: Full Mach-O symbol/stub resolution requires additional work
- **WebAssembly limited to header/section analysis**: No bytecode disassembly yet

## Troubleshooting

### Plugin not discovered
1. Verify plugin directory is directly under `plugins/` (not nested)
2. Confirm `manifest.toml` exists with correct `[plugin]` table
3. Restart Kerniq after adding the plugin
4. Run `kerniq plugins list` to verify loading

### "Ghidra not configured" error
1. Download Ghidra from [ghidra-sa.nsa.gov](https://ghidra-sa.nsa.gov/)
2. Set plugin setting: `ghidra_path = "/path/to/ghidra"`
3. Verify `support/analyzeHeadless.py` exists in the Ghidra directory

### Disassembly returns no instructions
1. Install Capstone: `pip install capstone`
2. Check that the target address is within a code section
3. Try with a smaller region (shorter length parameter)
4. Verify the architecture matches the binary (`binary_identify` first)

### "All disassembly backends failed" error
1. Install Capstone: `pip install capstone`
2. Or install radare2/rizin and set `radare2_path` plugin setting
3. Ensure the binary format is supported by the selected backend

### String extraction returns nothing
1. Check that `min_length` is appropriate (default 4)
2. Verify you're not filtering out all encodings
3. Use `binary_strings` with `include_ascii=true, include_utf8=true, include_utf16le=true`

## Dependencies

### Python dependencies
```toml
[dependencies]
pydantic = ">=2.0"  # Already required by Kerniq core
capstone = ">=5.0"   # Optional: full disassembly support
r2pipe = ">=1.8"     # Optional: radare2 Python bindings (if using r2)
```

### System dependencies
| Tool | Linux | macOS | Windows |
|------|-------|-------|---------|
| Capstone | `pip install capstone` | `pip install capstone` | `pip install capstone` |
| Ghidra | Download from NSA site | Download from NSA site | Download from NSA site |
| radare2/rizin | `apt install r2` / `rizin` | `brew install rizin` | choco install rizin |

## License

MIT — See [LICENSE](../../LICENSE) in the parent repository.

## Author

Kerniq Reverse Engineering Plugin developed for DimVerse's Kerniq project.
