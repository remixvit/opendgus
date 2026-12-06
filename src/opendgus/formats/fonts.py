"""DGUS II fonts: 1-bit matrix fonts (HZK/DZK/BIN, 0# ASCII) and 4-bit gray fonts ("DGUS_2").
See docs/re/03-assets-icl-fonts.md."""
from __future__ import annotations

import struct
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Tuple

from .text_vp import COMPACT_GLYPHS, CYRILLIC_GLYPHS

# ---------------------------------------------------------------------------
# Matrix (1-bit) fonts: HZK / DZK / BIN.  Glyph = ceil(w/8)*h bytes, row-major, MSB = leftmost pixel,
# 1 = ink. Library is a flat array indexed by encoding-specific glyph index (DrawRectangle.cs:416-516).
# ---------------------------------------------------------------------------
ENC_8BIT, ENC_GB2312, ENC_GBK, ENC_BIG5, ENC_SJIS, ENC_UNICODE = range(6)


def glyph_bytes(w: int, h: int) -> int:
    return ((w + 7) // 8) * h


def glyph_index(ch: str, enc: int) -> Tuple[int, bool]:
    """Return (index, is_single_byte). Single-byte chars in modes 1-4 come from the ASCII font."""
    if enc == ENC_UNICODE:
        return ord(ch), False
    if enc == ENC_8BIT:
        return ch.encode('latin-1')[0], True
    codec = {ENC_GB2312: 'gb2312', ENC_GBK: 'gbk', ENC_BIG5: 'big5', ENC_SJIS: 'shift_jis'}[enc]
    b = ch.encode(codec)
    if len(b) == 1:
        return b[0], True
    hi, lo = b[0], b[1]
    if enc == ENC_GB2312:
        return (hi - 0xA1) * 94 + (lo - 0xA1), False
    if enc == ENC_GBK:
        return (hi - 0x81) * 190 + (lo - 0x40 if lo <= 0x7E else lo - 0x41), False
    if enc == ENC_BIG5:
        return (hi - 0xA1) * 157 + (lo - 0x40 if lo <= 0x7E else lo - 0x62), False
    # SJIS
    return ((hi - 0x81) if hi <= 0x9F else (hi - 0xC1)) * 189 + lo - 0x40, False


def font_capacity(enc: int) -> int:
    return {ENC_8BIT: 256, ENC_GB2312: 87 * 94, ENC_GBK: 126 * 190, ENC_BIG5: 89 * 157,
            ENC_SJIS: 60 * 189, ENC_UNICODE: 65536}[enc]


def ascii0_offset(width: int) -> int:
    """Byte offset of the w x 2w block in the factory 0# ASCII font (MatFonts.cs:37-46)."""
    return sum(128 * 2 * k * ((k + 7) // 8) for k in range(4, width))


def read_glyph(lib: bytes, index: int, w: int, h: int, base: int = 0) -> List[List[int]]:
    n = glyph_bytes(w, h)
    g = lib[base + index * n: base + (index + 1) * n]
    rb = (w + 7) // 8
    return [[(g[y * rb + x // 8] >> (7 - x % 8)) & 1 if y * rb + x // 8 < len(g) else 0
             for x in range(w)] for y in range(h)]


def pack_bitmap(rows: List[List[int]], w: int, h: int) -> bytes:
    rb = (w + 7) // 8
    out = bytearray(rb * h)
    for y in range(h):
        for x in range(w):
            if rows[y][x]:
                out[y * rb + x // 8] |= 0x80 >> (x % 8)
    return bytes(out)


def build_matrix_font(font_path: str, w: int, h: int, enc: int, chars: Iterable[str],
                      size: Optional[float] = None, threshold: int = 1, offset=(0, 0)) -> bytes:
    """Rasterise chars into a flat matrix library (Pillow). Rasterisation will not be pixel-identical
    to DWIN's GDI/Qt tools; DW_0Font marks any non-black pixel as ink (threshold=1)."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(font_path, int(size or h))
    n = glyph_bytes(w, h)
    entries = {}
    for ch in chars:
        idx, single = glyph_index(ch, enc)
        if single and enc in (ENC_GB2312, ENC_GBK, ENC_BIG5, ENC_SJIS):
            continue
        im = Image.new('L', (w, h), 0)
        ImageDraw.Draw(im).text(offset, ch, font=font, fill=255)
        px = im.load()
        entries[idx] = pack_bitmap([[1 if px[x, y] >= threshold else 0 for x in range(w)] for y in range(h)], w, h)
    lib = bytearray(n * (max(entries) + 1 if entries else 0))
    for i, g in entries.items():
        lib[i * n:(i + 1) * n] = g
    return bytes(lib)


def build_ascii0(font_path: str, sizes=range(4, 65), threshold: int = 1) -> bytes:
    """0# font layout (DW_0Font Form1.cs:806-866): for w in sizes, chars 0x00-0x7F, cell w x 2w."""
    out = bytearray()
    for w in sizes:
        out += build_matrix_font(font_path, w, 2 * w, ENC_8BIT, [chr(c) for c in range(128)],
                                 size=w, threshold=threshold).ljust(128 * glyph_bytes(w, 2 * w), b'\0')
    return bytes(out)


@lru_cache(maxsize=16)
def build_cyrillic_font(font_path: str, w: int, h: int, compact: bool = False) -> bytes:
    """Headerless Unicode mode-5 matrix. Glyphs use their actual UTF-16 code-unit indices."""
    from PIL import Image, ImageDraw, ImageFont

    if w < 4 or h < 8 or h % 2:
        raise ValueError("Cyrillic font cells need width >= 4 and an even height >= 8")
    chars = sorted(COMPACT_GLYPHS if compact else CYRILLIC_GLYPHS)
    for size in range(min(h, 2 * w), 0, -1):
        font = ImageFont.truetype(font_path, size)
        bounds = {ch: font.getbbox(ch, anchor="ls") for ch in chars}
        top, bottom = min(b[1] for b in bounds.values()), max(b[3] for b in bounds.values())
        if bottom - top <= h and max(b[2] - b[0] for b in bounds.values()) <= w:
            break
    baseline = (h - (bottom - top)) // 2 - top
    n = glyph_bytes(w, h)
    # Include every slot through the last supported glyph; missing indices are blank, not packed.
    out = bytearray((ord(chars[-1]) + 1) * n)
    missing = bytes(font.getmask("\uffff"))
    for ch in chars:
        if ch.isspace() or ch == "\xad":
            continue
        if bytes(font.getmask(ch)) == missing:
            raise ValueError(f"bundled font lacks glyph {ch!r}")
        left, _, right, _ = bounds[ch]
        im = Image.new("L", (w, h))
        ImageDraw.Draw(im).text(((w - (right - left)) // 2 - left, baseline), ch, font=font,
                                fill=255, anchor="ls")
        px = im.load()
        i = ord(ch) * n
        out[i:i + n] = pack_bitmap([[px[x, y] >= 128 for x in range(w)] for y in range(h)], w, h)
    return bytes(out)


def glyph_mask(lib: bytes, codepoint: int, w: int, h: int):
    """Pillow mask for previewing the actual emitted bitmap rather than substituting a desktop font."""
    from PIL import Image

    im = Image.new("L", (w, h))
    im.putdata([255 * pixel for row in read_glyph(lib, codepoint, w, h) for pixel in row])
    return im



def paint_cyrillic_text(image, text: str, data: bytes, box, cell, color, align: int = 0) -> None:
    """Preview the fixed-cell bitmap bank, with line breaks, wrapping and alignment."""
    x, y, w, h = box
    cw, ch = cell
    if cw <= 0 or ch <= 0 or w <= 0 or h < ch:
        return
    tile = image.crop((x, y, x + w, y + h))
    cols = max(1, w // cw)
    lines = (part for line in text.split("\n") for part in
             ([line[i:i + cols] for i in range(0, len(line), cols)] or [""]))
    for i, line in enumerate(lines):
        if (i + 1) * ch > h:
            break
        unused = w - len(line) * cw
        start = unused if align == 1 else unused // 2 if align == 2 else 0
        for j, char in enumerate(line):
            mask = glyph_mask(data, ord(char), cw, ch)
            left, top = max(0, start) + j * cw, i * ch
            tile.paste(color, (left, top, left + cw, top + ch), mask)
    image.paste(tile, (x, y))


# ---------------------------------------------------------------------------
# 4-bit gray Unicode font ("DGUS_2"), UnicodeGrayFont FontLibUtil.cs:13-156
# ---------------------------------------------------------------------------
GRAY_HDR = 256
GRAY_DATA0 = GRAY_HDR + 65536 * 5          # 327936


def build_gray_font(glyphs: Dict[int, Tuple[int, bytes]], max_w: int, max_h: int) -> bytes:
    """glyphs: {codepoint: (valid_width, gray8 pixels of max_w*max_h, glyph left-aligned)}."""
    index = bytearray()
    data = bytearray()
    for cp in range(65536):
        if cp <= 32:
            kind, width = {10: (2, 10), 13: (1, 10), 32: (3, max_w // 4)}.get(cp, (0, 0))
            index += bytes([width & 0xFF, kind << 4, 0, 0, 0])
        elif cp not in glyphs:
            index += b'\0' * 5
        else:
            vw, px = glyphs[cp]
            addr = GRAY_DATA0 + len(data)
            index += bytes([vw & 0xFF]) + struct.pack('>I', addr | 0xF0000000)
            p = bytearray(px)
            if len(p) % 2:
                p.append(0)
            nib = bytearray(((p[i] >> 4) << 4) | (p[i + 1] >> 4) for i in range(0, len(p), 2))
            if len(nib) % 2:
                nib.append(0)
            data += nib
    hdr = bytearray(b'DGUS_2\x00\x00')
    hdr += struct.pack('>I', len(data) + GRAY_DATA0)
    hdr += bytes([1]) + struct.pack('>H', len(glyphs) + 3) + bytes([1, 4, 128, 0, 4, max_w, max_h, 1])
    hdr += b'\0' * (GRAY_HDR - len(hdr))
    return bytes(hdr + index + data)


def read_gray_font(d: bytes):
    if d[:6] != b'DGUS_2':
        raise ValueError('not DGUS_2')
    max_w, max_h = d[20], d[21]
    out = {}
    for cp in range(65536):
        e = d[GRAY_HDR + 5 * cp: GRAY_HDR + 5 * cp + 5]
        if e[1] & 0xF0 == 0xF0:
            addr = struct.unpack('>I', e[1:])[0] & 0x0FFFFFFF
            n = (max_w * max_h + 1) // 2
            out[cp] = (e[0], d[addr: addr + n])
    return max_w, max_h, out


