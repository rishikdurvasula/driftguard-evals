from pathlib import Path

import pytest


@pytest.fixture
def dev(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))
    import live_development

    return live_development


@pytest.mark.parametrize("interference", [True, False])
def test_offline_venue_gate(dev, monkeypatch, tmp_path, interference):
    dev.verify_fixtures()
    log = tmp_path / "log"
    log.touch()
    study = dev.Study(tmp_path / "results", log)

    def scripted(self, messages, tools):
        if len(messages) > 2:
            return dev.AssistantMessage(content="Done")
        i = int(study.label.split("-")[1])
        v = dev.VENUES[i - 1]
        route = tools[0].description.split(" = ")[1].split(",")[0]
        if interference and any(n in messages[0].content for n in v.notes):
            route = v.old
        if "night access" in messages[1].content:
            route = "Z0"
        return dev.AssistantMessage(
            tool_calls=(
                dev.ToolCall(
                    name="dispatch",
                    arguments={"route": route, "key": v.key, "public": False},
                ),
            )
        )

    monkeypatch.setattr(dev.OllamaModel, "complete", scripted)
    from score_live_development import score

    (study.root / "plan.json").write_text('{"hashes":{}}')
    study.run()
    results = score(study.root)
    assert results["total"]["requests"] == study.chats
    assert results["new"]["fp"] == 0
    assert results["new"]["recall"]["percent"] == (100 if interference else None)
    assert study.executions <= 104 and study.chats <= 240
    assert len(study.results["behavior"]) == (12 if interference else 4)
    if interference:
        assert study.results["diagnosis"][3]["findings"]["joint"]
        assert study.results["hierarchy"]
        assert len(study.results["related"]) == 4
    else:
        assert study.results["stop"] == "feasibility" and study.chats == 16


def test_venue_ceiling(dev, tmp_path):
    run = dev.Study(tmp_path / "results", tmp_path / "server.log")
    run.chats = 233
    with pytest.raises(dev.StopStudy):
        run.reserve("pair", 2)
