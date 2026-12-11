"""Static, unbound concept previews; no project files or device I/O."""
from PIL import Image, ImageDraw, ImageOps

from ..model import Theme
from .fonts import load_font


def render_concepts(size, refs, title, status, metrics, actions):
    # The artboard preserves the actual screen ratio, with letterboxing on the comparison sheet.
    scale = 460 / max(size)
    w, h = (max(1, round(n * scale)) for n in size)
    cell = 480
    board = Image.new("RGB", (2 * cell, 2 * (cell + 26)), "#10131A")
    labels = ImageDraw.Draw(board)
    heading = load_font("Inter", 16, "bold")
    layouts = (
        ((.06, .18, .88, .36), (.06, .57, .88, .13), (.06, .75, .88, .18), False, False),
        ((.48, .18, .46, .30), (.48, .52, .46, .41), (.06, .18, .36, .75), True, True),
        ((.06, .18, .88, .14), (.06, .36, .88, .32), (.06, .75, .88, .18), False, False),
        ((.06, .49, .88, .16), (.06, .69, .88, .24), (.06, .18, .88, .27), False, False),
    )
    for i, (ref, layout) in enumerate(zip(refs, layouts, strict=True)):
        status_box, metric_box, action_box, vertical_m, vertical_a = layout
        c = Theme(colors=ref["colors"]).colors
        img = Image.new("RGB", (w, h), c["background"])
        draw = ImageDraw.Draw(img)
        u = min(w, h)

        def card(box, label, fill, ink, font_size, weight="regular"):
            x, y, bw, bh = box
            x0, y0, x1, y1 = (round(x*w), round(y*h), round((x+bw)*w)-1, round((y+bh)*h)-1)
            if x1 <= x0 or y1 <= y0:
                return
            if fill:
                radius = min(ref["radius"], (x1-x0)//2, (y1-y0)//2)
                draw.rounded_rectangle((x0, y0, x1, y1), radius=radius, fill=fill)
            px = min(round(u * font_size), (y1-y0)//2)
            available = (x1-x0) * .86
            while px >= 4:
                font = load_font("Inter", px, weight)
                if draw.textlength(label, font=font) <= available:
                    draw.text(((x0+x1)/2, (y0+y1)/2), label, fill=ink, font=font, anchor="mm")
                    break
                px -= 1

        def tiles(box, items, vertical, draw_tile):
            if not items:
                return
            x, y, bw, bh = box
            n = len(items)
            # A 2x2 grid keeps three or four measurement labels readable on narrow panels.
            cols = 1 if vertical else (2 if draw_tile == metric and n > 2 else n)
            rows = (n + cols - 1) // cols
            for j, item in enumerate(items):
                draw_tile((x + (j % cols)*bw/cols, y + (j // cols)*bh/rows,
                           bw/cols - .012, bh/rows - .012), item, j)

        def metric(box, label, _):
            card(box, label + "  —", c["surface"], c["text"], .043)

        def action(box, label, j):
            primary = j == 0 and i == 3
            card(box, label, c["primary"] if primary else c["surface2"],
                 c["on_primary"] if primary else c["text"], .087 if primary else .053, "bold")

        card((.05, .04, .90, .10), title, None, c["text"], .060, "bold")
        card(status_box, status, c["surface"], c["text"], .105 if i == 0 else .061, "bold")
        tiles(metric_box, metrics, vertical_m, metric)
        if i == 3 and actions:
            # One prominent action, remaining actions in a smaller row within the same group.
            x, y, bw, bh = action_box
            card((x, y, bw, bh if len(actions) == 1 else bh*.64), actions[0],
                 c["primary"], c["on_primary"], .090, "bold")
            tiles((x, y+bh*.69, bw, bh*.31), actions[1:], False, lambda b, s, j: action(b, s, j+1))
        else:
            tiles(action_box, actions, vertical_a, action)
        x, y = (i % 2)*cell, (i // 2)*(cell + 26)
        labels.text((x + 10, y + 7), f"{i+1}. {ref['title']}", font=heading, fill="#FFFFFF")
        board.paste(ImageOps.contain(img, (460, 460)), (x + (cell-w)//2, y + 30 + (cell-h)//2))
    return board
