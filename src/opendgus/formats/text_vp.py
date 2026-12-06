"""Opt-in DGUS mode-5 text. VP addresses are 16-bit words, big endian."""

CYRILLIC = "utf-16-be"
# Printable Latin-1 (including spaces, quotes and °), the Russian alphabet, and common HMI punctuation.
# No NUL, 0xFFFF, surrogates or arbitrary BMP characters: only these glyphs are shipped.
CYRILLIC_GLYPHS = frozenset(
    "".join(chr(cp) for cp in (*range(0x20, 0x7f), *range(0xa0, 0x100), *range(0x410, 0x450)))
    + "Ёё–—‘’“”…№"
)


COMPACT_GLYPHS = frozenset(ch for ch in CYRILLIC_GLYPHS if ord(ch) <= 0x0451)
COMPACT_SUBSTITUTIONS = dict(zip(
    "\u2013\u2014\u2212\u2018\u2019\u201c\u201d\u2026\u2116\u2082",
    ("-", "-", "-", "'", "'", '"', '"', "...", "N", "2"),
))


def normalize_live_text(text: str, compact: bool = False) -> str:
    if not compact:
        return text
    return "".join(COMPACT_SUBSTITUTIONS.get(ch, ch if ch in COMPACT_GLYPHS or ch == "\n" else "?")
                   for ch in text)


def compact_text_config(enabled: bool) -> str:
    """Generate the ESP lookup from the same glyph set used to build the font."""
    lines = ["#pragma once", "#include <stdint.h>", f"#define DGUS_COMPACT_CYRILLIC {int(enabled)}",
             "#if DGUS_COMPACT_CYRILLIC",
             "inline const char *dgusCompactReplacement(uint32_t cp) {", "  switch (cp) {"]
    import json
    for ch, value in COMPACT_SUBSTITUTIONS.items():
        lines.append(f"    case 0x{ord(ch):04X}: return {json.dumps(value)};")
    lines += ["    default: break;", "  }",
              "  if (cp == 10 || (cp >= 0x20 && cp < 0x7f) || (cp >= 0xa0 && cp <= 0xff) ||",
              "      (cp >= 0x410 && cp <= 0x44f) || cp == 0x401 || cp == 0x451) return nullptr;",
              '  return "?";', "}", "#endif", ""]
    return "\n".join(lines)


def unicode_text_bytes(text: str, length: int, compact: bool = False) -> bytes:
    """Encode to exactly length VP words; trailing zeroes clear a previous longer value."""
    text = normalize_live_text(text, compact)
    glyphs = COMPACT_GLYPHS if compact else CYRILLIC_GLYPHS
    bad = next((ch for ch in text if ch not in glyphs and ch != "\n"), None)
    if bad is not None:
        raise ValueError(f"character {bad!r} (U+{ord(bad):04X}) is not in the Cyrillic live-text font")
    if len(text) > length:
        raise ValueError(f"Cyrillic live text contains {len(text)} characters; maximum is {length}")
    return text.encode(CYRILLIC).ljust(2 * length, b"\0")
