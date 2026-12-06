from PIL import ImageChops

from opendgus.compiler import compile_project, render_preview
from opendgus.model import Control, Display, Page, Project, Rect, Variable
from opendgus.widgets.basic import Number


def unit_bbox(image):
    red, green, blue = image.split()
    return ImageChops.multiply(ImageChops.subtract(red, green), ImageChops.subtract(blue, green)).point(lambda x: 255 if x > 100 else 0).getbbox()


def project():
    c = Control(id="fan", type="number", var="rpm", x=84, y=154, w=252, h=48,
                props={"align": "left", "int_digits": 4, "unit": "об/мин", "unit_size": 14,
                       "unit_color": "#ff00ff", "color": "#eeeeee"})
    card = Rect(id="tile", x=16, y=90, w=292, h=128, radius=18, fill="#181818")
    p = Project(display=Display.custom(480, 272), variables=[Variable(name="rpm", init=1200)],
                pages=[Page(id=0, elements=[card], controls=[c])])
    return p, c


def test_unit_stays_in_rounded_tile_in_preview_and_compiled_background():
    p, _ = project()
    preview, issues = render_preview(p, None, 0)
    compiled = compile_project(p, write=False)
    assert compiled.ok and not issues and not compiled.issues
    assert unit_bbox(preview) == unit_bbox(compiled.pages[0])
    left, top, right, bottom = unit_bbox(preview)
    assert 84 < left < right <= 300
    assert 154 <= top < bottom <= 202


def test_agent_and_editor_can_adjust_unit_inset_and_vertical_offset():
    p, c = project()
    props = Number.schema()["props"]["properties"]
    assert "unit_inset" in props and "unit_y" in props
    before = unit_bbox(render_preview(p, None, 0)[0])
    c.props.update(unit_inset=15, unit_y=27)
    after = unit_bbox(render_preview(p, None, 0)[0])
    assert before[2] - after[2] == 15
    assert after[1] == c.y + 27
