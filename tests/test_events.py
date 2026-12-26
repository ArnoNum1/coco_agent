import pytest

from coco.core.events import COCO_TRIGGER_EVENTS, Event, EventType, wakes_coco


def test_only_three_events_wake_coco() -> None:
    assert wakes_coco(EventType.USER_MESSAGE)
    assert wakes_coco("agent.report")
    assert wakes_coco(EventType.AGENT_QUESTION)
    assert not wakes_coco(EventType.APPROVAL_RESOLVED)
    assert not wakes_coco(EventType.TASK_UPDATED)
    assert not wakes_coco(EventType.COCO_MESSAGE)
    assert not wakes_coco(EventType.INSTANCE_SPAWNED)
    assert len(COCO_TRIGGER_EVENTS) == 3


@pytest.mark.parametrize(
    "event_type",
    [et for et in EventType if et not in COCO_TRIGGER_EVENTS],
    ids=lambda et: et.value,
)
def test_every_other_event_type_stays_silent(event_type: EventType) -> None:
    assert wakes_coco(event_type) is False


def test_event_defaults_and_trigger_flag() -> None:
    event = Event(group_id="default", type=EventType.USER_MESSAGE, actor="owner", payload={"text": "hi"})
    assert event.id
    assert event.seq == 0
    assert event.triggers_coco is True
    report = Event(group_id="default", type=EventType.AGENT_REPORT, actor="developer")
    assert report.triggers_coco is True
    finished = Event(group_id="default", type=EventType.INSTANCE_FINISHED, actor="developer")
    assert finished.triggers_coco is False
    assert event.model_dump(mode="json")["type"] == "user.message"
