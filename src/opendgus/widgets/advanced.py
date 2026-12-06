"""High-level wrappers around DGUS controls that were previously expert-only."""
from __future__ import annotations

import math
import string
from typing import Literal

from PIL import Image, ImageDraw
from pydantic import Field

from .base import Props, Record, Widget, touch_area, widget


def _rgb565(ctx, color: str) -> int:
    r, g, b = ctx.rgb(color)
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


class LiveTextProps(Props):
    color: str = "text"
    font_x: int = Field(12, ge=4, le=64)
    font_y: int = Field(24, ge=8, le=128)
    align: Literal["left", "center", "right"] = "left"


@widget
class LiveText(Widget):
    key = "live_text"
    title = "Live text"
    category = "display"
    doc = "Text written by the controller to a text variable. Uses the display font library."
    needs_var = True
    var_types = ("text",)
    verified = "csharp"
    runtime_input = "controller writes text VP"
    props_model = LiveTextProps

    def expand(self, ctx, c):
        p = self.props(c)
        var = ctx.var_of(c)
        if var.type != "text":
            raise ValueError("live_text needs a text variable")
        vals = dict(vp=ctx.require_var(c), x=c.x, y=c.y, x1=c.x, y1=c.y,
                    x2=c.x+c.w, y2=c.y+c.h, text_len=var.length,
                    font_x=p.font_x, font_y=p.font_y,
                    h_align={"left": 0, "right": 1, "center": 2}[p.align],
                    color=_rgb565(ctx, p.color))
        if not var.is_unicode_text:
            return [Record("text_display", vals)]
        if p.font_y % 2:
            raise ValueError("Cyrillic font height must be even (DGUS matrix requirement)")
        vals.update(text_len=var.length * 2, encode_mode=5, spacing_flag=True)
        return [Record("text_display", vals, unicode_font=(p.font_x, p.font_y))]


class ClockProps(Props):
    format: str = Field("H:Q:S", min_length=1, max_length=16,
                        description="Y year, M month, D day, W weekday, H hour, Q minute, S second")
    color: str = "text"
    font_x: int = Field(14, ge=4, le=64)


@widget
class Clock(Widget):
    key = "clock"
    title = "Clock"
    category = "display"
    doc = "Live display clock; the controller can set the RTC over UART."
    verified = "csharp"
    runtime_input = "display RTC; controller may set time over UART"
    props_model = ClockProps

    def expand(self, ctx, c):
        p = self.props(c)
        return [Record("rtc_text", dict(x=c.x, y=c.y, fmt=p.format, font_x=p.font_x,
                                         color=_rgb565(ctx, p.color)))]


class AnalogClockProps(Props):
    source: Literal["rtc", "controller"] = Field("rtc", description="Use the display RTC or angle variables written by ESP")
    hour_var: str | None = Field(None, description="Controller mode: uint16 VP variable for the hour hand, half-degrees")
    minute_var: str | None = Field(None, description="Controller mode: uint16 VP variable for the minute hand, half-degrees")
    second_var: str | None = Field(None, description="Controller mode: uint16 VP variable for the second hand, half-degrees")
    dial: str = "muted"
    hands: str = "text"
    seconds: str = "primary"
    ticks: Literal["quarters", "hours", "minutes", "none"] = Field("quarters", description="Dial tick density")
    rim: bool = Field(False, description="Draw a ring around the dial")
    second_hand: bool = Field(True, description="Show the accent second hand")
    hand_weight: Literal["thin", "regular", "bold"] = "regular"


@widget
class AnalogClock(Widget):
    key, title, category = "analog_clock", "Analog clock", "display"
    doc = "Analog clock with generated hands. Use source=controller with angle variables on displays without RTC."
    verified = "csharp"
    runtime_input = "Display RTC, or uint16 hand variables 0..719 (use BridgePanel::setClockHands)"
    props_model = AnalogClockProps

    def draw(self, ctx, c, img, pressed=False):
        x, y = c.x+c.w//2, c.y+c.h//2
        r = max(2,min(c.w,c.h)//2-3)
        draw = ImageDraw.Draw(img)
        p = self.props(c)
        color = ctx.rgb(p.dial)
        line_w = max(2, r//38)
        if p.rim:
            draw.ellipse((x-r,y-r,x+r,y+r),outline=color,width=max(1,r//64))
        step = {"none": 0, "minutes": 1, "hours": 5, "quarters": 15}[p.ticks]
        for i in range(0, 60, step) if step else ():
            angle = i * math.tau / 60
            u,v = math.sin(angle),-math.cos(angle)
            end = r-5
            start = end-(max(9,r//11) if i%15==0 else max(4,r//29))
            draw.line((round(x+start*u),round(y+start*v),round(x+end*u),round(y+end*v)),
                      fill=color,width=line_w if i%15==0 else max(1,line_w//2))

    def expand(self, ctx, c):
        p = self.props(c)
        r = min(c.w,c.h)//2-6
        if r < 26:
            raise ValueError("analog_clock needs at least 64x64 pixels")
        values = dict(x=c.x+c.w//2,y=c.y+c.h//2,icon_lib=ctx.icon_lib)
        fields = {"hour": p.hour_var, "minute": p.minute_var, "second": p.second_var}
        records = []
        if p.source == "controller":
            needed = [p.hour_var, p.minute_var] + ([p.second_var] if p.second_hand else [])
            if any(not name or name not in ctx.vps for name in needed):
                raise ValueError("Controller clock needs named hour/minute variables and a second variable if its hand is enabled")
            if len(set(needed)) != len(needed) or any(ctx.p.variable(name).type != "uint16" for name in needed):
                raise ValueError("Controller clock hand variables must be distinct uint16 variables")
        for name,frac,width,color in (("hour",.49,max(5,r//17),p.hands),
                                      ("minute",.72,max(3,r//30),p.hands),
                                      ("second",.84,max(2,r//70),p.seconds)):
            if name == "second" and not p.second_hand:
                values.update(icon_second=0xFFFF, second_cx=0, second_cy=0)
                continue
            length = int(r*frac)
            weight = {"thin": .72, "regular": 1., "bold": 1.4}[p.hand_weight]
            width = max(2, round(width*weight))
            hub = max(3,r//32) if name == "second" or (name == "minute" and not p.second_hand) else 0
            tail = max(7,r//8) if name == "second" else 1
            axis = max(hub+3,width//2+3)
            pivot = length+4
            hand = Image.new("RGB",(axis*2+1,pivot+max(tail,hub)+4),"black")
            draw = ImageDraw.Draw(hand)
            rgb = ctx.rgb(color)
            draw.line((axis,4,axis,pivot+tail),fill=rgb,width=width)
            if hub:
                draw.ellipse((axis-hub,pivot-hub,axis+hub,pivot+hub),fill=rgb)
            icon = ctx.icon(hand)
            if p.source == "controller":
                records.append(Record("icon_rotation", dict(
                    vp=ctx.vps[fields[name]], icon=icon, icon_xc=axis, icon_yc=pivot,
                    xc=values["x"], yc=values["y"], v_begin=0, v_end=720,
                    al_begin=0, al_end=720, icon_lib=ctx.icon_lib, mode=0, filter_set=0x10)))
            else:
                values.update({f"icon_{name}":icon,f"{name}_cx":axis,f"{name}_cy":pivot})
        return records if p.source == "controller" else [Record("analog_clock",values)]


class AsciiKeypadProps(Props):
    layout: Literal["lower","upper","symbols"] = "lower"


@widget
class AsciiKeypad(Widget):
    key, title, category = "ascii_keypad", "ASCII keypad", "input"
    doc = "Reports individual ASCII keys. Use three pages for lower/upper/symbols."
    verified = "csharp"
    runtime_input = "uint16 key VP: printable ASCII, backspace 8, done 13, cancel 27, next layout 256"
    needs_var = True
    var_types = ("uint16",)
    props_model = AsciiKeypadProps

    def _keys(self, c):
        layout = self.props(c).layout
        if layout == "symbols":
            chars = string.punctuation
            names = [chars[i:i+10] for i in range(0,len(chars),10)]
        else:
            names = ["1234567890","qwertyuiop","asdfghjkl","zxcvbnm"]
            if layout == "upper":
                names = [row.upper() for row in names]
        rows = [[(ch,ord(ch)) for ch in row] for row in names]
        rows.append([("ABC/123",256),("Пробел",32),("Стереть",8),("Отмена",27),("Готово",13)])
        if c.w < 300 or c.h < 140:
            raise ValueError("ascii_keypad needs at least 300x140 pixels")
        rh = c.h//len(rows)
        for row,keys in enumerate(rows):
            cw = c.w//len(keys)
            for col,(label,value) in enumerate(keys):
                yield c.x+col*cw+2,c.y+row*rh+2,cw-4,rh-4,label,value

    def draw(self, ctx, c, img, pressed=False):
        for x,y,w,h,label,_ in self._keys(c):
            ctx.r.rect(img,(x,y,x+w,y+h),"surface",radius=5)
            ctx.r.text(img,(x,y,w,h),label,None,max(10,min(w//5 if len(label)>1 else 22,h//2)),
                       "semibold","text","center","middle")

    def expand(self, ctx, c):
        vp = ctx.require_var(c)
        return [Record("return_key",dict(x1=x,y1=y,x2=x+w,y2=y+h,page=ctx.page.id,vp=vp,key_code=value))
                for x,y,w,h,_,value in self._keys(c)]


class QRProps(Props):
    module_pixels: int = Field(4, ge=1, le=7)
    foreground: str = "text"
    background: str = "background"


@widget
class QRCode(Widget):
    key = "qr"
    title = "QR code"
    category = "display"
    doc = "QR code generated by DGUS from a text variable supplied by the controller."
    needs_var = True
    var_types = ("text",)
    verified = "csharp"
    runtime_input = "controller writes text VP"
    props_model = QRProps

    def expand(self, ctx, c):
        p = self.props(c)
        if ctx.var_of(c).type != "text":
            raise ValueError("qr needs a text variable")
        return [Record("qr_code", dict(vp=ctx.require_var(c), x=c.x, y=c.y,
                                        unit_pixels=p.module_pixels, use_colors=True,
                                        color0=_rgb565(ctx, p.background),
                                        color1=_rgb565(ctx, p.foreground)))]


class ChoiceProps(Props):
    options: list[str] = Field(default_factory=lambda: ["Option 1", "Option 2"], min_length=2, max_length=12)
    color: str = "primary"
    background: str = "surface"
    text_color: str = "text"


@widget
class Choice(Widget):
    key = "choice"
    title = "Choice"
    category = "input"
    doc = "Select one of 2–12 labeled states; the selected option follows the variable."
    needs_var = True
    var_types = ("int16", "uint16")
    verified = "csharp"
    props_model = ChoiceProps

    def _cell(self, ctx, c, label: str, selected: bool, width: int) -> Image.Image:
        p = self.props(c)
        im = Image.new("RGB", (width, c.h), ctx.rgb(p.color if selected else p.background))
        r = ctx.local_renderer()
        r.text(im, (0, 0, width, c.h), label, None, max(10, min(c.h // 3, width // max(3, len(label)))),
               "semibold", "on_primary" if selected else p.text_color, "center", "middle")
        return im

    def draw(self, ctx, c, img, pressed=False):
        p = self.props(c)
        n = len(p.options)
        for i, label in enumerate(p.options):
            x1 = c.x + c.w * i // n
            x2 = c.x + c.w * (i + 1) // n
            img.paste(self._cell(ctx, c, label, i == 0, x2 - x1), (x1, c.y))

    def expand(self, ctx, c):
        p = self.props(c)
        vp = ctx.require_var(c)
        if ctx.var_of(c).type not in self.var_types:
            raise ValueError("choice needs a 16-bit numeric variable")
        n = len(p.options)
        out = []
        for i, label in enumerate(p.options):
            x1 = c.x + c.w * i // n
            x2 = c.x + c.w * (i + 1) // n
            ids = [ctx.icon(self._cell(ctx, c, label, i == value, x2 - x1), dedupe=False)
                   for value in range(n)]
            out.append(Record("return_key", dict(page=ctx.page.id, x1=x1, y1=c.y, x2=x2, y2=c.y+c.h,
                                                  vp=vp, key_code=i)))
            out.append(Record("var_icon", dict(vp=vp, x=x1, y=c.y, v_min=0, v_max=n-1,
                                                icon_min=ids[0], icon_max=ids[-1],
                                                icon_lib=ctx.icon_lib, mode=1)))
        return out


class CurveProps(Props):
    channel: int = Field(0, ge=0, le=7)
    min: int = Field(0, ge=0, le=65535)
    max: int = Field(100, ge=0, le=65535)
    color: str = "primary"
    point_spacing: int = Field(2, ge=1, le=255)


@widget
class Curve(Widget):
    key = "curve"
    title = "Live curve"
    category = "display"
    doc = "Scrolling data from a controller-written DGUS curve channel (0–7)."
    verified = "csharp"
    runtime_input = "controller streams samples to DGUS curve channel"
    props_model = CurveProps

    def draw(self, ctx, c, img, pressed=False):
        p = self.props(c)
        ctx.r.rect(img, (c.x, c.y, c.x+c.w, c.y+c.h), None, stroke=p.color, stroke_width=1)

    def expand(self, ctx, c):
        p = self.props(c)
        if p.max <= p.min:
            raise ValueError("curve max must be greater than min")
        scale = max(1, min(65535, c.h * 256 // (p.max - p.min)))
        return [Record("curve", dict(x1=c.x, y1=c.y, x2=c.x+c.w, y2=c.y+c.h,
                                     y_central=c.y+c.h//2, vd_central=(p.min+p.max)//2,
                                     mul_y=scale, channel=p.channel, dis_hor=p.point_spacing,
                                     color=_rgb565(ctx, p.color)))]
