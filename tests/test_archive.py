from coco.core.archive import read_history, search_history, visible_messages
from coco.core.demo import build_demo_events


def test_visible_messages_excludes_internal_events() -> None:
    events = build_demo_events()
    visible = visible_messages(events)
    assert visible
    types = {m["type"] for m in visible}
    assert types <= {"user.message", "coco.message", "agent.report", "agent.question", "system.notice"}
    assert "instance.step" not in types
    assert "todo.updated" not in types
    assert "approval.requested" not in types
    seqs = [m["seq"] for m in visible]
    assert seqs == sorted(seqs)


def test_search_history_finds_and_snippets() -> None:
    events = build_demo_events()
    hits = search_history(events, "single-flight")
    assert hits
    top = hits[0]
    assert "single-flight" in top["snippet"].lower()
    assert top["id"]
    assert top["seq"] > 0
    assert search_history(events, "绝不存在这个词xyz") == []
    capped = search_history(events, "", limit=2)
    assert len(capped) == 2


def test_read_history_by_id_and_recent() -> None:
    events = build_demo_events()
    hits = search_history(events, "日志脱敏", limit=1)
    assert hits
    rows = read_history(events, message_id=hits[0]["id"])
    assert 2 <= len(rows) <= 3
    assert any(r["id"] == hits[0]["id"] for r in rows)
    assert read_history(events, message_id="missing-id") == []
    recent = read_history(events, limit=2)
    assert len(recent) == 2
    assert recent[-1]["seq"] == visible_messages(events)[-1]["seq"]
