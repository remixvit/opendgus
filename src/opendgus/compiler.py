"""Compile an OpenDGUS project into a DWIN_SET folder (what the display loads from SD or UART).

    result = compile_project(project, project_folder, out_dir)

Pipeline per page: background + static elements -> widget artwork -> (press-effect page if needed) -> widget
expansion into DGUS primitives. Then: icon library, slot allocation, 13/14/22.bin, T5LCFG.CFG, manifest, vars.h.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

from . import widgets as _widgets  # noqa: F401  (registers widgets)
from .codegen.addresses import c_header
from .device.font_upload import font_changes, font_manifest, prior_fonts
from .formats import controls as C
from .formats import icl as ICL
from .formats import spec as S
from .formats import specs as _specs  # noqa: F401  (registers specs)
from .formats.cfg import CfgOptions, build_cfg
from .formats.fonts import build_cyrillic_font, paint_cyrillic_text
from .formats.text_vp import normalize_live_text, unicode_text_bytes
from .model import Control, Page, Project, Text, Variable
from .profiles import JPEG_LIMIT
from .render.fonts import font_path, load_font
from .render.page import PageRenderer, rgb
from .widgets.base import Record, get as get_widget

SLOT = 256 * 1024
RESERVED_SLOTS = {0, 12, 13, 14, 22}          # 0# font, input method, touch, display, init values
ICON_LIB_PLACEHOLDER = 0xEE
DIGITS = "0123456789-."
BOOT_PAGE = 0
MISSING_BOOT_PAGE = (
    "DWIN starts on page 0, but this project has no page 0, so the display will be blank after reset. "
    "Make the intended home screen page 0 (or copy it to page 0) and update navigation links to match."
)


@dataclass
class Issue:
    level: str          # "error" | "warning"
    where: str
    message: str

    def __str__(self):
        return f"{self.level}: {self.where}: {self.message}"


@dataclass
class BuildResult:
    out_dir: Path
    files: dict[str, dict] = field(default_factory=dict)        # name -> {slot, size, sha256}
    pages: dict[int, Image.Image] = field(default_factory=dict)  # device page id -> rendered picture
    press_pages: dict[int, int] = field(default_factory=dict)    # user page -> press-effect page
    vps: dict[str, int] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    icon_count: int = 0
    fonts: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not any(i.level == "error" for i in self.issues)


class BuildError(Exception):
    pass


class Context:
    """What widgets see while they draw and expand."""

    def __init__(self, project: Project, folder: Optional[Path], result: BuildResult):
        self.p = project
        self.folder = folder
        self.theme = project.theme
        self.r = PageRenderer(project, folder)
        self.result = result
        self.vps = result.vps
        self.icons: list[Image.Image] = []
        self._icon_ids: dict[str, int] = {}
        self._digit_sets: dict[tuple, tuple[int, list[int]]] = {}
        self.icon_lib = ICON_LIB_PLACEHOLDER
        self.page: Optional[Page] = None
        self.base: Optional[Image.Image] = None       # background + elements
        self.drawn: Optional[Image.Image] = None      # + widget artwork
        self._next_press = max((p.id for p in project.pages), default=0) + 1

    # -- variables
    def var_of(self, c: Control) -> Variable:
        if not c.var:
            raise BuildError(f"{c.id}: widget '{c.type}' needs a variable (var)")
        return self.p.variable(c.var)

    def require_var(self, c: Control) -> int:
        self.var_of(c)
        return self.vps[c.var]

    # -- pages
    def press_page(self, page_id: int) -> int:
        if page_id not in self.result.press_pages:
            self.result.press_pages[page_id] = self._next_press
            self._next_press += 1
        return self.result.press_pages[page_id]

    # -- images
    def icon(self, img: Image.Image, dedupe: bool = True) -> int:
        """Add an icon to the library. Use dedupe=False for sequences that must stay consecutive (frames)."""
        img = img.convert("RGB")
        if not dedupe:
            self.icons.append(img)
            return len(self.icons) - 1
        h = hashlib.sha1(img.tobytes() + repr(img.size).encode()).hexdigest()
        if h not in self._icon_ids:
            self._icon_ids[h] = len(self.icons)
            self.icons.append(img)
        return self._icon_ids[h]

    def base_crop(self, c: Control) -> Image.Image:
        return self.base.crop((c.x, c.y, c.x + c.w, c.y + c.h))

    def drawn_crop(self, x: int, y: int, w: int, h: int) -> Image.Image:
        return self.drawn.crop((x, y, x + w, y + h)).convert("RGB")

    def bg_color_at(self, x: int, y: int) -> tuple[int, int, int]:
        x = min(max(0, x), self.base.width - 1)
        y = min(max(0, y), self.base.height - 1)
        return self.base.getpixel((x, y))[:3]

    def local_renderer(self) -> PageRenderer:
        return self.r

    def rgb(self, color: str) -> tuple[int, int, int]:
        return rgb(self.theme.resolve(color))

    def font(self, size: int, weight: str = "regular", name: Optional[str] = None):
        return load_font(name or self.theme.font, size, weight, str(self.folder) if self.folder else None)

    def digit_set(self, font: Optional[str], weight: str, height: int, color: str, bg) -> tuple[int, list[int]]:
        """12 consecutive icons '0123456789-.' (equal-width digits and minus, narrow dot)."""
        key = (font, weight, height, color, tuple(bg))
        if key in self._digit_sets:
            return self._digit_sets[key]
        f = self.font(max(6, round(height * 1.12)), weight, font)
        dw = int(max(f.getlength(ch) for ch in "0123456789")) + max(2, height // 30)
        widths = [dw] * 11 + [int(f.getlength(".")) + max(4, height // 12)]
        fg = self.rgb(color)
        ids = []
        for ch, w in zip(DIGITS, widths):
            im = Image.new("RGB", (w, height), tuple(bg))
            ImageDraw.Draw(im).text((w / 2, height / 2), ch, font=f, fill=fg, anchor="mm")
            ids.append(self.icon(im))
        if ids != list(range(ids[0], ids[0] + 12)):
            # identical glyph images were deduplicated; re-add as a contiguous block
            ids = []
            for ch, w in zip(DIGITS, widths):
                im = Image.new("RGB", (w, height), tuple(bg))
                ImageDraw.Draw(im).text((w / 2, height / 2), ch, font=f, fill=fg, anchor="mm")
                self.icons.append(im)
                ids.append(len(self.icons) - 1)
        self._digit_sets[key] = (ids[0], widths)
        return self._digit_sets[key]

    def warn(self, c: Control, msg: str) -> None:
        self.result.issues.append(Issue("warning", c.id, msg))


# ------------------------------------------------------------------ helpers

def _raw_record(ctx: Context, c: Control) -> Record:
    key = c.type.split(":", 1)[1]
    if key not in S.REGISTRY:
        raise BuildError(f"{c.id}: unknown DGUS control {key!r}")
    spec = S.REGISTRY[key]
    vals = dict(c.props)
    names = {f.name for f in spec.fields}
    if spec.kind == "touch":
        vals.setdefault("page", ctx.page.id)
        for k, v in (("x1", c.x), ("y1", c.y), ("x2", c.x + c.w), ("y2", c.y + c.h)):
            vals.setdefault(k, v)
    else:
        if "x" in names:
            vals.setdefault("x", c.x)
        if "y" in names:
            vals.setdefault("y", c.y)
    if c.var and "vp" in names:
        vals.setdefault("vp", ctx.require_var(c))
    S.encode(key, screen=(ctx.p.display.width, ctx.p.display.height), **vals)   # report bad fields early
    return Record(key, vals)


def _init_bin(project: Project, vps: dict[str, int]) -> bytes:
    """22.bin: byte image of variable memory (offset = VP*2), loaded at power-on when CFG 0x05.5 is set."""
    data = bytearray(0x20000)
    for v in project.variables:
        a = vps[v.name] * 2
        if v.type == "text":
            raw = (unicode_text_bytes(str(v.init), v.length, project.display.compact_cyrillic) if v.is_unicode_text
                   else str(v.init).encode("latin-1", "replace")[:v.length])
            data[a:a + len(raw)] = raw
        elif v.type in ("int32", "uint32"):
            data[a:a + 4] = (int(v.init) & 0xFFFFFFFF).to_bytes(4, "big")
        else:
            data[a:a + 2] = (int(v.init) & 0xFFFF).to_bytes(2, "big")
    return bytes(data)


def _check_unicode_vps(project: Project, vps: dict[str, int]) -> None:
    """Prevent expanded Unicode VP ranges from overwriting adjacent explicitly assigned variables."""
    ranges = [(v, vps[v.name], vps[v.name] + v.words) for v in project.variables]
    for v, start, end in ranges:
        if v.text_encoding is not None and v.type != "text":
            raise BuildError(f"{v.name}: Cyrillic encoding requires a text variable")
        if not v.is_unicode_text:
            continue
        if end > 0x10000:
            raise BuildError(f"{v.name}: Cyrillic text exceeds the last VP address")
        for other, lo, hi in ranges:
            if other is not v and start < hi and lo < end:
                raise BuildError(f"{v.name}: Cyrillic text overlaps variable {other.name}")
        try:
            unicode_text_bytes(str(v.init), v.length, project.display.compact_cyrillic)
        except ValueError as e:
            raise BuildError(f"{v.name}: {e}") from e


def _alloc_slots(sizes: list[tuple[str, int]], first: int, total_slots: int, taken: set[int]) -> dict[str, int]:
    """First-fit contiguous slot runs, preferring `first` upward, then wrapping from 15."""
    out = {}
    for name, size in sizes:
        n = max(1, math.ceil(size / SLOT))
        order = list(range(first, total_slots)) + list(range(15, first))
        for s in order:
            run = range(s, s + n)
            if s + n <= total_slots and not any(x in taken for x in run):
                out[name] = s
                taken.update(run)
                break
        else:
            raise BuildError(f"{name} ({size} bytes, {n} slots) does not fit in {total_slots * SLOT // 2**20} MB "
                             "flash; use fewer/smaller images or a bigger flash")
    return out


def _vars_header(project: Project, vps: dict[str, int]) -> str:
    return c_header(project, vps)


def check_elements(project: Project, page: Page, folder: Optional[Path], issues: list) -> None:
    """Warn about static elements that leave the screen or text that does not fit its box."""
    W, H = project.display.width, project.display.height
    base = str(folder) if folder else None
    for el in page.elements:
        if not getattr(el, "visible", True) or not hasattr(el, "w"):
            continue
        if el.x < 0 or el.y < 0 or el.x + el.w > W or el.y + el.h > H:
            issues.append(Issue("warning", el.id, f"{el.type} ({el.x},{el.y} {el.w}x{el.h}) goes outside the "
                                                  f"{W}x{H} screen"))
        if isinstance(el, Text) and el.text:
            f = load_font(el.font or project.theme.font, el.size, el.weight, base)
            asc, desc = f.getmetrics()
            lines = el.text.split("\n")
            need_w = max(f.getlength(line) for line in lines)
            ink = [f.getbbox(line) for line in lines if line.strip()] or [(0, 0, 0, 0)]
            ink_h = max(b[3] for b in ink) - min(b[1] for b in ink)          # real glyph height, not line box
            need_h = round((asc + desc) * 1.15) * (len(lines) - 1) + ink_h
            if need_w > el.w + 2 or need_h > el.h + max(4, el.size // 4):
                short = el.text if len(el.text) <= 24 else el.text[:22] + "..."
                issues.append(Issue("warning", el.id, f"text \"{short}\" needs {int(need_w)}x{need_h} px but its box "
                                                      f"is {el.w}x{el.h}; widen it or use a smaller size"))

# ------------------------------------------------------------------ fast single-page preview (editor)

def render_preview(project: Project, folder: Optional[Path], page_id: int,
                   pressed: tuple[str, ...] = ()) -> tuple[Image.Image, list[Issue]]:
    """Render one page as the device will show it in its initial state, without building icon libraries.
    `pressed` lists control ids drawn in their pressed look. Much faster than compile_project."""
    project.ensure_ids()
    res = BuildResult(Path("."))
    res.vps.update(project.allocate_vps())
    ctx = Context(project, Path(folder) if folder else None, res)
    page = project.page(page_id)
    ctx.page = page
    ctx.base = ctx.r.render(page)
    ctx.drawn = ctx.base.convert("RGBA")
    for c in page.controls:
        if not c.visible or c.type.startswith("raw:"):
            continue
        try:
            w = get_widget(c.type)
            w.draw(ctx, c, ctx.drawn, pressed=False)
            if c.id in pressed and w.has_press_effect:
                w.draw(ctx, c, ctx.drawn, pressed=True)
        except Exception as e:
            res.issues.append(Issue("error", c.id, f"{c.type}: {e}"))
    # show the initial value of dynamic widgets the way the device will (toggle on, number digits...)
    for c in page.controls:
        if not c.visible or c.type.startswith("raw:") or not c.var:
            continue
        try:
            _draw_initial_state(ctx, c, ctx.drawn)
        except Exception as e:
            res.issues.append(Issue("warning", c.id, f"preview: {e}"))
    return ctx.drawn.convert("RGB"), res.issues


def _draw_initial_state(ctx: Context, c: Control, img: Image.Image) -> None:
    from .widgets import basic as B
    from .widgets.advanced import LiveText
    w = get_widget(c.type)
    var = ctx.var_of(c)
    v = int(var.init) if var.type != "text" else 0
    if isinstance(w, LiveText) and var.is_unicode_text:
        p = w.props(c)
        compact = ctx.p.display.compact_cyrillic
        text = str(var.init)
        unicode_text_bytes(text, var.length, compact)
        text = normalize_live_text(text, compact)
        data = build_cyrillic_font(font_path("Inter"), p.font_x, p.font_y, compact)
        paint_cyrillic_text(img, text, data, (c.x, c.y, c.w, c.h), (p.font_x, p.font_y),
                            (*ctx.rgb(p.color), 255), {"left": 0, "right": 1, "center": 2}[p.align])
    elif isinstance(w, B.Button):
        p = w.props(c)
        if p.selected_color and isinstance(p.action, B.SetAction) and v == p.action.value:
            img.paste(w.selected_art(ctx, c), (c.x, c.y))
    elif isinstance(w, B.Toggle):
        img.paste(w.art(ctx, c, bool(v)), (c.x, c.y))
    elif isinstance(w, B.Progress):
        p = w.props(c)
        img.paste(w.frame(ctx, c, min(max(v, p.min), p.max)), (c.x, c.y))
    elif isinstance(w, B.Indicator):
        st = w.props(c).states
        if 0 <= v < len(st):
            img.paste(w.art(ctx, c, st[v]), (c.x, c.y))
    elif isinstance(w, B.Number):
        p = w.props(c)
        dec = var.decimals if p.decimals is None else p.decimals
        uw = w._unit_w(ctx, c, p)
        bg = ctx.bg_color_at(c.x + (c.w - uw) // 2, c.y + c.h // 2)
        icon0, widths = ctx.digit_set(p.font, p.weight, c.h, p.color, bg)
        s = str(abs(v)).rjust(dec + 1, "0")
        txt = ("-" if v < 0 else "") + (s[:-dec] + "." + s[-dec:] if dec else s)
        if p.leading_zeros:
            ip = txt.split(".")[0].lstrip("-").rjust(p.int_digits, "0")
            txt = ("-" if v < 0 else "") + ip + ("." + txt.split(".")[1] if dec else "")
        glyphs = [ctx.icons[icon0 + DIGITS.index(ch)] for ch in txt]
        x = c.x + c.w - uw - sum(g.width for g in glyphs) if p.align == "right" else c.x
        for g in glyphs:
            img.paste(g, (x, c.y))
            x += g.width
    elif isinstance(w, B.Slider):
        p = w.props(c)
        k, _ = w.geometry(c, p)
        ctx_drawn = ctx.drawn
        knob = w.knob_art(ctx, c, p, k)
        f = 0 if p.max == p.min else (min(max(v, p.min), p.max) - p.min) / (p.max - p.min)
        if p.vertical:
            img.paste(knob, (c.x + (c.w - k) // 2, round(c.y + c.h - k - f * (c.h - k))))
        else:
            img.paste(knob, (round(c.x + f * (c.w - k)), c.y + (c.h - k) // 2))
        ctx.drawn = ctx_drawn


# ------------------------------------------------------------------ main entry

def compile_project(project: Project, folder: Optional[Path] = None, out_dir: Optional[Path] = None,
                    write: bool = True) -> BuildResult:
    project.ensure_ids()
    folder = Path(folder) if folder else None
    out_dir = Path(out_dir) if out_dir else (folder / "build" / "DWIN_SET" if folder else Path("build/DWIN_SET"))
    res = BuildResult(out_dir)
    try:
        res.vps.update(project.allocate_vps())
        _check_unicode_vps(project, res.vps)
    except Exception as e:
        res.issues.append(Issue("error", "variables", str(e)))
        return res
    unicode_names = {v.name for v in project.variables if v.is_unicode_text}
    d = project.display
    W, H = d.width, d.height
    ctx = Context(project, folder, res)
    touch: list[bytes] = []
    show: dict[int, list[Record]] = {}
    pending_touch: list[Record] = []

    ids = [p.id for p in project.pages]
    if len(ids) != len(set(ids)):
        res.issues.append(Issue("error", "pages", "duplicate page ids"))
        return res
    if BOOT_PAGE not in ids:
        res.issues.append(Issue("warning", "pages", MISSING_BOOT_PAGE))
    ss = project.screensaver
    if ss.enabled and (ss.page not in ids or any(f not in ids for f in ss.frame_pages)):
        res.issues.append(Issue("warning", "screensaver", "its page was deleted; choose the image again"))

    for page in sorted(project.pages, key=lambda p: p.id):
        ctx.page = page
        ctx.base = ctx.r.render(page)
        ctx.drawn = ctx.base.convert("RGBA")
        check_elements(project, page, folder, res.issues)
        page_controls = [c for c in page.controls if c.visible]
        for c in page_controls:
            if c.x < 0 or c.y < 0 or c.x + c.w > W or c.y + c.h > H:
                res.issues.append(Issue("error", c.id, f"outside the {W}x{H} screen"))
            if c.type.startswith("raw:"):
                continue
            try:
                get_widget(c.type).draw(ctx, c, ctx.drawn, pressed=False)
            except Exception as e:  # report and keep building the rest
                res.issues.append(Issue("error", c.id, f"{c.type}: {e}"))
        res.pages[page.id] = ctx.drawn.convert("RGB")
        recs: list[Record] = []
        for c in page_controls:
            try:
                if c.var in unicode_names and c.type != "live_text":
                    raise BuildError("Cyrillic text variables are supported by the Live text widget only")
                if c.type.startswith("raw:"):
                    recs.append(_raw_record(ctx, c))
                else:
                    recs += get_widget(c.type).expand(ctx, c)
            except Exception as e:
                res.issues.append(Issue("error", c.id, f"{c.type}: {e}"))
        if page.id in res.press_pages:
            press = ctx.drawn.copy()
            for c in page_controls:
                if not c.type.startswith("raw:"):
                    try:
                        w = get_widget(c.type)
                        if w.has_press_effect:
                            w.draw(ctx, c, press, pressed=True)
                    except Exception as e:
                        res.issues.append(Issue("error", c.id, f"{c.type}: {e}"))
            res.pages[res.press_pages[page.id]] = press.convert("RGB")
        for r in recs:
            r.kind = S.REGISTRY[r.spec].kind
            (pending_touch if r.kind == "touch" else show.setdefault(page.id, [])).append(r)
        # touch overlap check (same page)
        areas = [(r, (r.values.get("x1", 0), r.values.get("y1", 0), r.values.get("x2", 0), r.values.get("y2", 0)))
                 for r in pending_touch if r.values.get("page") == page.id]
        for i, (_, a) in enumerate(areas):
            for _, b in areas[i + 1:]:
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    res.issues.append(Issue("warning", f"page {page.id}",
                                            f"touch areas {a} and {b} overlap (the first one wins on most units)"))

    if not res.ok:
        return res

    # ---- images
    limit = JPEG_LIMIT.get(d.cpu, JPEG_LIMIT["T5L1"])
    enc = lambda im: ICL.encode_icl_jpeg(im, quality=90, subsampling="4:4:4", cpu="T5L2" if limit > 300000 else "T5L1")
    pages_icl = ICL.build_icl({pid: enc(im) for pid, im in res.pages.items()}, max_size=limit)
    icons_icl = ICL.build_icl({i: enc(im) for i, im in enumerate(ctx.icons)}, max_size=limit) if ctx.icons else b""
    res.icon_count = len(ctx.icons)

    # ---- flash slots
    total = d.flash_mb * 4
    bg = 32 if d.flash_mb >= 16 else 23
    taken = set(RESERVED_SLOTS)
    n_bg = max(1, math.ceil(len(pages_icl) / SLOT))
    if any(s in taken for s in range(bg, bg + n_bg)) or bg + n_bg > total:
        res.issues.append(Issue("error", "flash", f"page images ({len(pages_icl)} bytes) do not fit at slot {bg}"))
        return res
    taken.update(range(bg, bg + n_bg))
    try:
        slots = _alloc_slots([("icons", len(icons_icl))] if icons_icl else [], bg + n_bg, total, taken)
    except BuildError as e:
        res.issues.append(Issue("error", "flash", str(e)))
        return res
    icon_slot = slots.get("icons", 0)

    # Matrix fonts have IDs 0..47 on T5L, and still share slots with ICLs and configuration files.
    # Keep all previous assignments as-is and leave explicitly selected font/icon slots untouched.
    font_matrices = sorted({r.unicode_font for recs in show.values() for r in recs if r.unicode_font})
    font_files: dict[str, tuple[int, bytes]] = {}
    font_slots: dict[tuple[int, int], int] = {}
    if font_matrices:
        for r in (*pending_touch, *(r for recs in show.values() for r in recs)):
            for field in S.REGISTRY[r.spec].fields:
                if field.role in ("font", "icon_lib"):
                    value = r.values.get(field.name, field.default)
                    if isinstance(value, int) and 0 <= value < total:
                        taken.add(value)
        try:
            fonts = {dim: build_cyrillic_font(font_path("Inter"), *dim, d.compact_cyrillic)
                     for dim in font_matrices}
            names = {dim: f"Cyrillic font {dim[0]}x{dim[1]}" for dim in fonts}
            locations = _alloc_slots([(names[dim], len(data)) for dim, data in fonts.items()],
                                     24, min(48, total), taken | set(range(24)))
            for (w, h), data in fonts.items():
                slot = locations[names[(w, h)]]
                font_slots[w, h] = slot
                font_files[f"{slot}_cyrillic_{w}x{h}.HZK"] = (slot, data)
        except (ValueError, OSError, BuildError) as e:
            res.issues.append(Issue("error", "Cyrillic fonts", str(e)))
            return res

    # ---- 13 / 14
    def finalize(r: Record) -> bytes:
        vals = {k: (icon_slot if k.endswith("icon_lib") and v == ICON_LIB_PLACEHOLDER else v)
                for k, v in r.values.items()}
        if r.unicode_font:
            vals["font1"] = font_slots[r.unicode_font]
        return S.encode(r.spec, screen=(W, H), **vals)

    touch = [finalize(r) for r in sorted(pending_touch, key=lambda r: r.values.get("page", 0))]
    b13 = C.build_13(touch)
    b14 = C.build_14({pid: [finalize(r) for r in recs] for pid, recs in show.items()} or {0: []})
    if len(b13) > SLOT or len(b14) > SLOT:
        res.issues.append(Issue("error", "flash", "13.bin or 14.bin is larger than 256 KB"))
        return res

    files = {
        "13.bin": (13, b13), "14.bin": (14, b14), "22.bin": (22, _init_bin(project, res.vps)),
        f"{bg}_pages.icl": (bg, pages_icl),
        "T5LCFG.CFG": (None, build_cfg(CfgOptions(
            rotation=d.rotation, uart_crc=d.uart_crc, load_22=True, touch_auto_upload=d.touch_auto_upload,
            touch_beep=d.touch_beep, background_icl=bg, baud=d.baud, backlight=d.backlight,
            backlight_standby=d.standby.enabled, backlight_standby_level=d.standby.level,
            backlight_standby_time_ms=d.standby.timeout_s * 1000))),
    }
    if icons_icl:
        files[f"{icon_slot}_icons.icl"] = (icon_slot, icons_icl)
    files.update(font_files)
    for name, (slot, data) in files.items():
        res.files[name] = {"slot": slot, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    if write:
        res.fonts = font_changes(prior_fonts(out_dir.parent / "manifest.json"), font_manifest(res.files))
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in out_dir.iterdir():
            if old.is_file():
                old.unlink()
        for name, (_, data) in files.items():
            (out_dir / name).write_bytes(data)
        meta = out_dir.parent
        (meta / "vars.h").write_text(_vars_header(project, res.vps), encoding="utf-8")
        unicode_vars = {v.name: v.length for v in project.variables if v.is_unicode_text}
        (meta / "manifest.json").write_text(json.dumps({
            "project": project.name, "display": project.display.model_dump(), "files": res.files,
            "variables": {k: f"0x{v:04X}" for k, v in res.vps.items()},
            **({"unicode_text": unicode_vars} if unicode_vars else {}),
            "press_pages": res.press_pages, "icons": res.icon_count,
            "screensaver": project.screensaver.model_dump(),
            "issues": [str(i) for i in res.issues]}, indent=2), encoding="utf-8")
    return res
