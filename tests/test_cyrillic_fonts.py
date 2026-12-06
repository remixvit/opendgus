"""Native Cyrillic: plaintext, exported records, actual font banks and emulator VP writes."""

import json
import math

from PIL import Image, ImageChops

from opendgus.compiler import RESERVED_SLOTS, SLOT, compile_project, render_preview
from opendgus.emulator import Device
from opendgus.formats.controls import parse_14
from opendgus.formats.fonts import glyph_bytes, glyph_mask
from opendgus.model import Control, Display, Page, Project, Text, Variable
from opendgus.render.fonts import load_font

TEXT = "Ёж, съешь ещё — №7. Синяя"
BOX = (20, 20, 340, 68)


def project(initial=TEXT, length=32, **var_args):
    vars = [Variable(name="message", type="text", text_encoding="utf-16-be", length=length,
                     init=initial, **var_args), Variable(name="counter", init=123)]
    return Project(variables=vars, pages=[Page(id=0, controls=[
        Control(type="live_text", var="message", x=20, y=20, w=320, h=48)])])


def test_native_font_record_initial_vp_and_render(tmp_path):
    p = project()
    r = compile_project(p, tmp_path)
    assert r.ok, r.issues
    addr = r.vps["message"]
    assert r.vps["counter"] == addr + 32

    d = r.out_dir
    name, = [name for name in r.files if name.endswith(".HZK")]
    meta = r.files[name]
    assert name == f"{meta['slot']}_cyrillic_12x24.HZK"
    assert 24 <= meta["slot"] < 48
    assert not RESERVED_SLOTS.intersection(range(meta["slot"], meta["slot"] + math.ceil(meta["size"] / SLOT)))
    assert all(not n.startswith("0_") for n in r.files)
    matrix = (d / name).read_bytes()
    assert len(matrix) == (ord("№") + 1) * glyph_bytes(12, 24)
    assert glyph_mask(matrix, ord("Ё"), 12, 24).getbbox()
    assert glyph_mask(matrix, ord("ё"), 12, 24).tobytes() != glyph_mask(matrix, ord("е"), 12, 24).tobytes()
    assert glyph_mask(matrix, ord("я"), 12, 24).tobytes() != glyph_mask(matrix, ord("?"), 12, 24).tobytes()

    raw, = parse_14((d / "14.bin").read_bytes())[0]
    assert raw[:2] == b"\x5a\x11"
    assert raw[0x16:0x18] == b"\x00\x40"
    assert raw[0x19] == meta["slot"]
    assert raw[0x1a:0x1d] == bytes([12, 24, 0x85])
    initial = (d / "22.bin").read_bytes()
    assert initial[2 * addr:2 * (addr + 32)] == TEXT.encode("utf-16-be").ljust(64, b"\0")
    assert initial[2 * (addr + 32):2 * (addr + 33)] == b"\x00\x7b"
    assert json.loads((d.parent / "manifest.json").read_text(encoding="utf8"))["unicode_text"] == {"message": 32}

    dev = Device(d)
    assert not dev.warnings
    assert dev.var("message") == TEXT
    assert dev.var("counter") == 123
    bitmap = glyph_mask(matrix, ord("Ё"), 12, 24)
    first_cell = dev.render().crop((20, 20, 32, 44))
    bg = first_cell.getpixel((0, 0))
    assert ImageChops.difference(first_cell, Image.new("RGB", first_cell.size, bg)).getbbox()
    # The top left character is rendered from the generated matrix, not a stand-in font.
    ink_pixels = {(x, y) for y in range(24) for x in range(12) if bitmap.getpixel((x, y))}
    assert ink_pixels == {(x, y) for y in range(24) for x in range(12) if first_cell.getpixel((x, y)) != bg}
    x, y = min(ink_pixels)
    assert not any("text_display" in note for note in dev.notes)
    dev.set_var("message", "яя")
    assert dev.var("message") == "яя"
    assert dev.read_vp(addr, 4) == [0x044f, 0x044f, 0, 0]
    assert dev.var("counter") == 123
    dev.set_var("message", "")
    assert dev.var("message") == ""
    assert ImageChops.difference(dev.render().crop(BOX), Image.new("RGB", (320, 48), bg)).getbbox() is None
    preview, issues = render_preview(p, tmp_path, 0)
    assert not issues
    assert preview.getpixel((20 + x, 20 + y)) != preview.getpixel((20, 20))


def test_static_cyrillic_glyphs_are_not_notdef(tmp_path):
    p = Project(pages=[Page(id=0, elements=[Text(text="Ёж и ёлка", x=20, y=20, w=300, h=40)])])
    for weight in ("light", "regular", "semibold", "bold"):
        font = load_font("Inter", 24, weight)
        assert bytes(font.getmask("Ж")) != bytes(font.getmask("\uffff"))
        assert bytes(font.getmask("Ё")) != bytes(font.getmask("Е"))
    r = compile_project(p, tmp_path)
    assert r.ok
    page = r.pages[0]
    all_bg = Image.new("RGB", page.size, page.getpixel((0, 0)))
    assert ImageChops.difference(page, all_bg).getbbox()
    assert not any(n.endswith(".HZK") for n in r.files)


def test_font_sizes_reused_and_flash_slots_do_not_overlap(tmp_path):
    p = project()
    p.pages[0].controls.extend([
        Control(type="live_text", var="message", x=300, y=110, w=400, h=80),
        Control(type="live_text", var="message", x=300, y=190, w=400, h=100, props={"font_x": 18, "font_y": 30}),
        Control(type="raw:rtc_text", x=100, y=400, props={"lib_id": 24}),
        Control(type="number", var="counter", x=20, y=210, w=100, h=28),
    ])
    r = compile_project(p, tmp_path)
    assert r.ok, r.issues
    banks = [(m["slot"], m["size"]) for n, m in r.files.items() if n.endswith(".HZK")]
    assert len(banks) == 2
    assert all(slot != 24 for slot, _ in banks)
    occupied = {24}
    for m in r.files.values():
        if m["slot"] is not None:
            span = set(range(m["slot"], m["slot"] + math.ceil(m["size"] / SLOT)))
            assert not occupied.intersection(span)
            occupied |= span


def test_invalid_unicode_projects_report_error_before_writing(tmp_path):
    p = project("Ёлка😀")
    assert "U+1F600" in str(compile_project(p, tmp_path).issues)
    p = project("Привет", length=2)
    assert "maximum is 2" in str(compile_project(p, tmp_path).issues)
    p = project(vp=0xFFF0)
    assert "last VP address" in str(compile_project(p, tmp_path).issues)
    p = project(vp=0x5000)
    p.variables[1].vp = 0x501F
    assert "overlaps variable" in str(compile_project(p, tmp_path).issues)
    p = project()
    p.pages[0].controls[0].props["font_y"] = 23
    assert "height must be even" in str(compile_project(p, tmp_path).issues)
    p = project()
    p.pages[0].controls.append(Control(type="qr", var="message", x=30, y=100))
    assert "Live text widget only" in str(compile_project(p, tmp_path).issues)
    p = project()
    p.display = Display(flash_mb=8)
    p.pages[0].controls[0].props.update(font_x=64, font_y=128)
    assert "does not fit" in str(compile_project(p, tmp_path).issues)
    assert not (tmp_path / "build").exists()


def test_legacy_live_text_keeps_its_old_layout_and_project_json(tmp_path):
    p = project("Café")
    p.variables[0].text_encoding = None
    p.save(tmp_path)
    assert "text_encoding" not in (tmp_path / "project.json").read_text(encoding="utf8")
    r = compile_project(p, tmp_path)
    assert r.ok, r.issues
    assert r.vps["counter"] == r.vps["message"] + 16
    assert not any(n.endswith(".HZK") for n in r.files)
    raw, = parse_14((r.out_dir / "14.bin").read_bytes())[0]
    assert raw[0x16:0x1d] == b"\0 \0\0\x0c\x18\0"
    b = (r.out_dir / "22.bin").read_bytes()
    assert b[0xA000:0xA004] == "Café".encode("latin-1")



def test_compact_font_preserves_cyrillic_and_normalizes_live_punctuation(tmp_path):
    from opendgus.formats.text_vp import compact_text_config, normalize_live_text
    value = "\u0401\u0451 \u2116\u2014\u2026 CO\u2082"
    expected = "\u0401\u0451 N-... CO2"
    p = project(value)
    p.display.compact_cyrillic = True
    r = compile_project(p, tmp_path)
    assert r.ok, r.issues
    name, = [name for name in r.files if name.endswith(".HZK")]
    font = (r.out_dir / name).read_bytes()
    assert len(font) == (0x451 + 1) * glyph_bytes(12, 24)
    assert len(font) < 55 * 1024
    assert glyph_mask(font, 0x401, 12, 24).getbbox() and glyph_mask(font, 0x451, 12, 24).getbbox()
    dev = Device(r.out_dir)
    assert not dev.warnings
    assert dev.var("message") == expected == normalize_live_text(value, True)
    dev.set_var("message", "\u044f\u2014\u0410")
    assert dev.var("message") == "\u044f-\u0410"
    assert dev.var("counter") == 123
    preview, issues = render_preview(p, tmp_path, 0)
    assert not issues and preview.crop(BOX).getbbox() == dev.render().crop(BOX).getbbox()
    cpp = compact_text_config(True)
    assert "#define DGUS_COMPACT_CYRILLIC 1" in cpp
    assert 'case 0x2014: return "-";' in cpp and 'case 0x2026: return "...";' in cpp


def test_compact_length_checked_after_expanding_ellipsis(tmp_path):
    p = project("\u2026", length=2)
    p.display.compact_cyrillic = True
    assert "maximum is 2" in str(compile_project(p, tmp_path).issues)
