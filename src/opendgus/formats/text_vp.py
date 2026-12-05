"""Opt-in DGUS mode-5 text. VP addresses are 16-bit words, big endian."""

CYRILLIC = "utf-16-be"
# Printable Latin-1 (including spaces, quotes and °), the Russian alphabet, and common HMI punctuation.
# No NUL, 0xFFFF, surrogates or arbitrary BMP characters: only these glyphs are shipped.
CYRILLIC_GLYPHS = frozenset(
    "".join(chr(cp) for cp in (*range(0x20, 0x7f), *range(0xa0, 0x100), *range(0x410, 0x450)))
    + "Ёё–—‘’“”…№"
)


def unicode_text_bytes(text: str, length: int) -> bytes:
    """Encode to exactly length VP words; trailing zeroes clear a previous longer value."""
    bad = next((ch for ch in text if ch not in CYRILLIC_GLYPHS and ch != "\n"), None)
    if bad is not None:
        raise ValueError(f"character {bad!r} (U+{ord(bad):04X}) is not in the Cyrillic live-text font")
    if len(text) > length:
        raise ValueError(f"Cyrillic live text contains {len(text)} characters; maximum is {length}")
    return text.encode(CYRILLIC).ljust(2 * length, b"\0")
