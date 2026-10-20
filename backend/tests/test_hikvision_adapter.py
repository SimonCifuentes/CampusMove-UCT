import os

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-secret-of-at-least-thirty-two-characters")

from app.integrations.hikvision import (
    HikCentralAdapter,
    MockHikvisionAdapter,
    build_hikvision_adapter,
)


def test_mock_readings_errors_disconnect_and_duplicate_id():
    adapter = MockHikvisionAdapter()
    read = adapter.read_plate(4, "AB-CD-12", event_id="event-1")
    assert read.source == "SIMULATOR" and read.status == "READ"
    assert read.observed_plate == "AB-CD-12"
    assert adapter.read_plate(4, "AB-CD-12", event_id="event-1").event_id == read.event_id
    assert adapter.read_plate(4, None, unreadable=True).status == "UNREADABLE"
    adapter.set_connected(4, False)
    disconnected = adapter.read_plate(4, "AB-CD-12")
    assert disconnected.status == "DISCONNECTED" and disconnected.observed_plate is None
    adapter.set_connected(4, True)
    assert adapter.read_plate(4, "ZZ-YY-99").status == "READ"


def test_mock_barrier_has_distinct_open_passage_and_close_states():
    adapter = MockHikvisionAdapter()
    assert adapter.barrier_state(2) == "CLOSED"
    assert adapter.confirm_passage(2) is False
    opened = adapter.request_open(2)
    assert opened.status == "OPENED" and adapter.barrier_state(2) == "OPEN"
    assert adapter.confirm_passage(2) is True
    adapter.set_connected(2, False)
    assert adapter.request_open(2).status == "DEVICE_ERROR"
    assert adapter.confirm_passage(2) is False
    assert adapter.close_barrier(2).status == "DEVICE_ERROR"
    adapter.set_connected(2, True)
    assert adapter.close_barrier(2).state == "CLOSED"
    assert adapter.confirm_passage(2) is False


def test_adapter_selection_keeps_mock_default_and_real_mode_read_only():
    assert isinstance(build_hikvision_adapter("mock"), MockHikvisionAdapter)
    assert isinstance(build_hikvision_adapter("hikcentral"), HikCentralAdapter)
    assert build_hikvision_adapter("hikcentral").read_configured is False
    with pytest.raises(ValueError, match="HIKVISION_MODE"):
        build_hikvision_adapter("other")
