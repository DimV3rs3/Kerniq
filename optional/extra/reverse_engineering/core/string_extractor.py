"""String extraction from binary files.

Supports ASCII, UTF-8, and UTF-16/Unicode string extraction with
configurable minimum length and offset tracking.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


@dataclass
class StringMatch:
    """A single extracted string with its position."""
    offset: int
    text: str
    encoding: str  # "ascii", "utf8", "utf16le", "utf16be"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "offset": self.offset,
            "text": self.text[:2048],  # Truncate very long strings for LLM consumption
            "encoding": self.encoding,
            "length": len(self.text),
        }


class StringExtractor:
    """Extract readable strings from binary data."""

    def __init__(self, min_length: int = 4):
        self.min_length = max(min_length, 2)

    def extract_all(
        self,
        path: str,
        max_bytes: Optional[int] = None,
        include_ascii: bool = True,
        include_utf8: bool = True,
        include_utf16le: bool = True,
        include_utf16be: bool = False,
    ) -> List[StringMatch]:
        """Extract all strings from a file.

        Args:
            path: Path to the binary file.
            max_bytes: Maximum bytes to scan (None for entire file).
            include_ascii: Extract 7-bit ASCII strings.
            include_utf8: Extract UTF-8 encoded strings.
            include_utf16le: Extract UTF-16 little-endian strings.
            include_utf16be: Extract UTF-16 big-endian strings.

        Returns:
            List of StringMatch objects sorted by offset.
        """
        try:
            with open(path, "rb") as f:
                data = f.read(max_bytes or (1024 * 1024 * 64))  # Default max 64 MB
        except (OSError, IOError) as e:
            logger.error("Cannot read file for string extraction: %s", e)
            return []

        results: List[StringMatch] = []

        if include_ascii:
            results.extend(self._extract_ascii(data))
        if include_utf8:
            results.extend(self._extract_utf8(data))
        if include_utf16le:
            results.extend(self._extract_utf16(data, "little"))
        if include_utf16be:
            results.extend(self._extract_utf16(data, "big"))

        # Sort by offset and deduplicate overlapping strings
        results.sort(key=lambda s: (s.offset, -len(s.text)))
        return self._deduplicate(results)

    def extract_ascii(self, path: str, max_bytes: Optional[int] = None) -> List[StringMatch]:
        """Extract ASCII strings only."""
        try:
            with open(path, "rb") as f:
                data = f.read(max_bytes or (1024 * 1024 * 64))
        except (OSError, IOError):
            return []
        return self._extract_ascii(data)

    def extract_utf8(self, path: str, max_bytes: Optional[int] = None) -> List[StringMatch]:
        """Extract UTF-8 strings only."""
        try:
            with open(path, "rb") as f:
                data = f.read(max_bytes or (1024 * 1024 * 64))
        except (OSError, IOError):
            return []
        return self._extract_utf8(data)

    def extract_utf16(self, path: str, max_bytes: Optional[int] = None, endian: str = "little") -> List[StringMatch]:
        """Extract UTF-16 strings."""
        try:
            with open(path, "rb") as f:
                data = f.read(max_bytes or (1024 * 1024 * 64))
        except (OSError, IOError):
            return []
        return self._extract_utf16(data, endian)

    def search_strings(
        self,
        path: str,
        query: str,
        max_bytes: Optional[int] = None,
        case_sensitive: bool = False,
    ) -> List[StringMatch]:
        """Search for specific strings in a binary file."""
        all_strings = self.extract_all(path, max_bytes=max_bytes)

        if not case_sensitive:
            query_lower = query.lower()
            return [s for s in all_strings if query_lower in s.text.lower()]
        else:
            return [s for s in all_strings if query in s.text]

    def _extract_ascii(self, data: bytes) -> List[StringMatch]:
        """Extract 7-bit ASCII strings."""
        results = []
        current_chars = []
        start_offset = None

        for i, b in enumerate(data):
            # Printable ASCII (0x20-0x7E) or common whitespace/control chars
            if 0x20 <= b <= 0x7E or b in (0x0A, 0x0D, 0x09):
                if start_offset is None:
                    start_offset = i
                current_chars.append(chr(b) if b >= 0x20 else (" " if b == 0x0D else "\n" if b == 0x0A else "\t"))
            else:
                if len(current_chars) >= self.min_length:
                    text = "".join(current_chars).rstrip("\n\r\t")
                    if text.strip():  # Skip strings that are only whitespace
                        results.append(StringMatch(
                            offset=start_offset,
                            text=text,
                            encoding="ascii",
                        ))
                current_chars = []
                start_offset = None

        # Handle string at end of file
        if len(current_chars) >= self.min_length:
            text = "".join(current_chars).rstrip("\n\r\t")
            if text.strip():
                results.append(StringMatch(
                    offset=start_offset or 0,
                    text=text,
                    encoding="ascii",
                ))

        return results

    def _extract_utf8(self, data: bytes) -> List[StringMatch]:
        """Extract UTF-8 encoded strings."""
        results = []
        i = 0
        length = len(data)

        while i < length - self.min_length + 1:
            # Check for potential multi-byte UTF-8 start byte
            if data[i] >= 0xC2 and data[i] <= 0xF4:  # Start of valid multi-byte sequence
                seq_len = 0
                if data[i] < 0xE0:
                    seq_len = 2
                elif data[i] < 0xF0:
                    seq_len = 3
                elif data[i] < 0xF5:
                    seq_len = 4

                if seq_len > 0 and i + seq_len <= length:
                    try:
                        test_seq = data[i:i+seq_len]
                        text = test_seq.decode("utf-8")
                        # Any printable character may start a run; the minimum
                        # length is enforced on the accumulated text below. The
                        # old gate demanded min_length//2 characters from a
                        # single decode, which is never true for 2-byte
                        # sequences — every Cyrillic/CJK string was dropped.
                        if all(c.isprintable() or c in ('\n', '\r', '\t') for c in text):
                            # Collect more consecutive characters
                            chars = [text]
                            j = i + seq_len
                            while j < length:
                                if data[j] >= 0xC2 and data[j] <= 0xF4:
                                    remaining_seq_len = 0
                                    if data[j] < 0xE0:
                                        remaining_seq_len = 2
                                    elif data[j] < 0xF0:
                                        remaining_seq_len = 3
                                    elif data[j] < 0xF5:
                                        remaining_seq_len = 4

                                    next_text = ""
                                    if remaining_seq_len > 0 and j + remaining_seq_len <= length:
                                        next_text = data[j:j+remaining_seq_len].decode("utf-8", errors="ignore")
                                    # The old condition compared a character
                                    # count with a byte count (always false),
                                    # so no continuation was ever appended, and
                                    # a failing continuation left j unmoved —
                                    # an infinite loop on random bytes. Both are
                                    # fixed here: accept any printable decode and
                                    # always advance or break.
                                    if next_text and all(c.isprintable() for c in next_text):
                                        chars.append(next_text)
                                        j += remaining_seq_len
                                        continue
                                    break
                                elif 0x20 <= data[j] <= 0x7E:
                                    # ASCII printable continuation
                                    ascii_end = j
                                    while ascii_end < length and 0x20 <= data[ascii_end] <= 0x7E:
                                        ascii_end += 1
                                    chars.append(data[j:ascii_end].decode("ascii"))
                                    j = ascii_end
                                else:
                                    break

                            full_text = "".join(chars)
                            if len(full_text) >= self.min_length // 2:
                                results.append(StringMatch(
                                    offset=i,
                                    text=full_text[:4096],
                                    encoding="utf8",
                                ))
                                i = j
                                continue
                    except UnicodeDecodeError:
                        pass

            i += 1

        return results

    def _extract_utf16(self, data: bytes, endian: str = "little") -> List[StringMatch]:
        """Extract UTF-16 encoded strings."""
        results = []
        if not data:
            return results

        # Determine byte order marker
        if endian == "little":
            null_byte = b"\x00"
            char_bytes = 2
        else:
            null_byte = b"\x00"
            char_bytes = 2

        i = 0
        length = len(data) - 1  # At least 2 bytes for a character

        while i < length:
            # Check if this looks like a UTF-16 code unit (non-null byte followed by null, or vice versa)
            is_null_pair = data[i] == 0 and data[i + 1] == 0
            is_printable = 0x20 <= data[i] <= 0x7E and data[i + 1] == 0

            if not is_null_pair:
                # Try to decode as UTF-16LE or UTF-16BE
                try:
                    enc = "utf-16-le" if endian == "little" else "utf-16-be"
                    test = data[i:i+2].decode(enc)
                    if 0x20 <= ord(test) <= 0x7E or test in ("\n", "\r", "\t"):
                        chars = [test]
                        j = i + 2
                        while j + 1 < length:
                            ch = data[j:j+2].decode(enc, errors="ignore")
                            if not ch or ord(ch) == 0 or (ord(ch) < 0x20 and ch not in ("\n", "\r", "\t")):
                                break
                            chars.append(ch)
                            j += 2

                        text = "".join(chars)
                        if len(text) >= self.min_length // 2:
                            results.append(StringMatch(
                                offset=i,
                                text=text[:4096],
                                encoding=f"utf16{endian}",
                            ))
                            i = j
                            continue
                except (UnicodeDecodeError, ValueError):
                    pass

            i += 2 if endian == "little" else 2

        return results

    def _deduplicate(self, strings: List[StringMatch]) -> List[StringMatch]:
        """Remove overlapping string matches. Keep the longer one."""
        if not strings:
            return []

        filtered = [strings[0]]
        for s in strings[1:]:
            # Skip if this string overlaps with the last kept one
            if s.offset < filtered[-1].offset + len(filtered[-1].text):
                # Overlaps — keep only if longer and starts after
                if len(s.text) > len(filtered[-1].text) * 2:
                    filtered.pop()
                    filtered.append(s)
            else:
                filtered.append(s)

        return filtered

    @staticmethod
    def summarize(strings: List[StringMatch], max_strings: int = 50, context_chars: int = 20) -> str:
        """Create a compact summary of extracted strings for LLM consumption."""
        if not strings:
            return "(no strings found)"

        lines = []
        unique_encodings = set()
        encoding_counts = {}

        # Group by encoding
        enc_groups = {"ascii": [], "utf8": [], "utf16le": [], "utf16be": []}
        for s in strings:
            enc = s.encoding
            if enc not in enc_groups:
                enc_groups[enc] = []
            enc_groups[enc].append(s)

        for enc, items in enc_groups.items():
            if not items:
                continue
            encoding_counts[enc] = len(items)

        # Show summary line
        parts = [f"Total strings found: {len(strings)}"]
        for enc, count in sorted(encoding_counts.items()):
            parts.append(f"{enc}: {count}")
        lines.append(" | ".join(parts))
        lines.append("")

        # Show up to max_strings with context
        shown = 0
        for s in strings:
            if shown >= max_strings:
                break

            prefix = f"[{s.encoding}]"
            display_text = s.text[:128]
            lines.append(f"{prefix} @ {hex(s.offset)}: \"{display_text}\"")
            shown += 1

        if shown < len(strings):
            lines.append(f"\n... and {len(strings) - shown} more strings (use offset filtering to retrieve specific regions)")

        return "\n".join(lines)
