from types import SimpleNamespace as N

from opendgus.ai import agent, openai_provider, anthropic_provider
from opendgus.tools import core as T
import pytest


def test_add_page_items_is_atomic_and_update_accepts_known_widget_props(tmp_path, monkeypatch):
    monkeypatch.setattr(T.SESSION, "folder", None)
    T.create_project(str(tmp_path / "p"), width=480, height=480)
    T.add_variable("key", "uint16")
    button = dict(type="button", x=10, y=20, w=100, h=44, var="key", props={"label": "Next"})
    before = (T.SESSION.require() / "project.json").read_bytes()
    with pytest.raises(T.ToolError, match=r"controls\[1\]"):
        T.add_page_items(0, controls=[button, {**button, "props": {"not_valid": True}}])
    assert (T.SESSION.require() / "project.json").read_bytes() == before
    assert "add_page_items" in {tool.name for tool in agent.tool_defs()}
    out = T.add_page_items(0, elements=[dict(type="text", text="Title")], controls=[button, button])
    assert len(set(out["controls"])) == 2 and len(out["elements"]) == 1
    result = T.update_item(out["controls"][0], {"y": 60, "label": "Назад"})
    assert result["y"] == 60 and result["props"]["label"] == "Назад"
    assert T.update_item(out["controls"][0], {"props": {"label": "Готово"}})["props"]["label"] == "Готово"


@pytest.mark.parametrize("over_limit", [False, True])
def test_openai_round_budget_and_notice(monkeypatch, over_limit):
    monkeypatch.setattr(openai_provider, "tool_defs", lambda: [N(name="edit", description="edit", schema={})])
    monkeypatch.setattr(openai_provider, "project_context", lambda: "test context")
    monkeypatch.setattr(openai_provider, "run_tool", lambda *_: agent.ToolOutcome(True, "{}", summary="saved"))
    rounds_to_do = agent.MAX_TOOL_ROUNDS + 1 if over_limit else 45
    call_count = 0
    def create(**_):
        nonlocal call_count
        call_count += 1
        calls = [N(id=f"call_{call_count}",type="function",function=N(name="edit",arguments="{}"))]
        if call_count>rounds_to_do:
            calls = []
        return N(choices=[N(finish_reason="tool_calls" if calls else "stop",
                            message=N(content=None,tool_calls=calls))])
    client = N(chat=N(completions=N(create=create)))
    events = []
    session = agent.ChatSession()
    openai_provider.chat(session, "do work", events.append, client=client, streaming=False)
    assert sum(e["type"]=="tool_result" for e in events)==min(rounds_to_do,agent.MAX_TOOL_ROUNDS)
    assert not any(e["type"]=="error" for e in events)
    assert events[-1]["stop_reason"]==("tool_rounds" if over_limit else "stop")
    if over_limit:
        assert "сохранены" in events[-2]["message"]
        assert session.history[-1]["role"]=="tool"


def test_claude_stops_with_notice_at_its_round_budget(monkeypatch):
    from contextlib import nullcontext
    monkeypatch.setattr(anthropic_provider,"MAX_TOOL_ROUNDS",2)
    monkeypatch.setattr(anthropic_provider,"tool_defs",lambda:[N(name="edit",description="edit",schema={})])
    monkeypatch.setattr(anthropic_provider,"project_context",lambda:"test context")
    monkeypatch.setattr(anthropic_provider,"run_tool",lambda *_:agent.ToolOutcome(True,"{}"))
    class Stream:
        def __iter__(self): return iter(())
        def get_final_message(self):
            return N(stop_reason="tool_use",content=[N(type="tool_use",name="edit",id="x",input={})])
    fake=N(beta=N(messages=N(stream=lambda **_:nullcontext(Stream()))))
    monkeypatch.setattr(anthropic_provider.anthropic,"Anthropic",lambda **_:fake)
    events=[]
    anthropic_provider.chat(agent.ChatSession(),"do work",events.append)
    assert events[-2]["type"]=="notice"
    assert events[-1]["stop_reason"]=="tool_rounds"
