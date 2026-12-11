import io

from PIL import Image

from opendgus.ai.agent import project_context, run_tool, system_prompt, tool_defs
from opendgus.tools import core as T


def test_catalogue_search_understands_visual_brief_without_brand():
    dark = T.search_design_references("Промышленный экран, тёмный фон, крупные цифры", 2)
    assert dark[0]["id"] == "industrial-dark"
    assert dark[0]["source"].endswith("/linear.app/DESIGN.md")
    assert T.search_design_references("спокойный светлый интерфейс")[0]["id"] == "quiet-light"
    assert len(T.search_design_references("", 50)) == 4
    assert len(T.search_design_references("изделие 123")) == 4
    assert {r["id"] for r in T.search_design_references("насос скважины")[:2]} == {"field-contrast", "process-blue"}


def test_embedded_agent_previews_and_remembers_style_without_changing_project(tmp_path, monkeypatch):
    folder = tmp_path / "panel"
    monkeypatch.setattr(T.SESSION, "folder", None)
    T.create_project(str(folder), width=480, height=480)
    start = (folder / "project.json").read_bytes()
    defs = {td.name: td for td in tool_defs()}
    assert "search_design_references" in system_prompt()
    assert T.get_project()["design_reference"] is None
    ids = ["industrial-dark", "quiet-light"]
    out = run_tool(defs["preview_design_references"], {"page": 0, "reference_ids": ids})
    assert out.ok
    with Image.open(io.BytesIO(out.png)) as preview:
        assert preview.size == (960, 502)
        assert preview.getpixel((0, 100)) != preview.getpixel((480, 100))
    assert not (folder / "design_reference.json").exists()
    assert (folder / "project.json").read_bytes() == start
    assert not run_tool(defs["remember_design_reference"], {"reference_id": "../other"}).ok
    assert run_tool(defs["remember_design_reference"], {"reference_id": ids[0]}).ok
    assert (folder / "project.json").read_bytes() == start
    T.open_project(str(folder))
    assert T.get_project()["design_reference"]["id"] == ids[0]
    assert ids[0] in project_context()
    T.create_project(str(tmp_path / "other"), width=480, height=480)
    assert T.get_project()["design_reference"] is None

def test_four_concepts_for_coarse_pump_brief_without_project(monkeypatch):
    monkeypatch.setattr(T.SESSION, "folder", None)
    ids = [r["id"] for r in T.search_design_references("Насос скважины")]
    definitions = {td.name: td for td in tool_defs()}
    args = dict(reference_ids=ids, title="Насос скважины", status_label="Состояние насоса",
                metric_labels=[], action_labels=["Пуск", "Стоп"])
    result = run_tool(definitions["preview_design_concepts"], args)
    assert result.ok
    assert all(f"{i}. " in result.summary for i in range(1, 5))
    with Image.open(io.BytesIO(result.png)) as preview:
        assert preview.size == (960, 1012)
    args["reference_ids"] = ids[:3] + ids[:1]
    assert not run_tool(definitions["preview_design_concepts"], args).ok
    assert T.SESSION.folder is None
