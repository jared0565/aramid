import pytest

from aramid import queue
from aramid.ledger import Ledger
from aramid.models import Event, EventType


def make(tmp_path):
    return Ledger(tmp_path / "ledger.db")


def ev(n):
    return Event(EventType.RUN_STARTED, f"run-{n}", f"2026-01-01T00:00:0{n}+00:00", payload={"n": n})


def ids(events):
    return [e.run_id for e in events]


@pytest.fixture
def reads(monkeypatch):
    """One entry for each time the log was really read."""
    count = []
    real = Ledger._read_events
    monkeypatch.setattr(Ledger, "_read_events", lambda self: count.append(1) or real(self))
    return count


def test_outside_a_block_every_call_reads_the_log(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    assert ids(led.events()) == ids(led.events()) == ["run-1"]
    assert len(reads) == 2


def test_inside_a_block_the_log_is_read_one_time(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ids(led.events()) == ["run-1"]
        led.open_findings()                # it reads through events() too
    assert len(reads) == 1


def test_each_call_gets_its_own_list(tmp_path):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events().clear()
        assert ids(led.events()) == ["run-1"]


def test_a_write_through_this_ledger_is_seen_by_the_next_read(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        led.append(ev(2))
        assert ids(led.events()) == ["run-1", "run-2"]
        assert ids(led.events()) == ["run-1", "run-2"]
    assert len(reads) == 2


def test_another_writer_is_not_seen_until_the_block_ends(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        other.append(ev(2))
        assert ids(led.events()) == ["run-1"]
    assert ids(led.events()) == ["run-1", "run-2"]


def test_the_block_ends_when_the_body_raises(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with pytest.raises(ZeroDivisionError):
        with led.read_once():
            led.events()
            1 / 0
    led.events()
    led.events()
    assert len(reads) == 3


def test_a_block_inside_a_block_changes_nothing(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events()
        with led.read_once():
            led.events()
        led.events()                       # the inner block's end did not drop what the outer one holds
    assert len(reads) == 1


def test_a_later_block_reads_again(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
    other.append(ev(2))
    with led.read_once():
        assert ids(led.events()) == ["run-1", "run-2"]


def test_a_block_after_one_that_raised_reads_again(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with pytest.raises(ZeroDivisionError):
        with led.read_once():
            led.events()
            1 / 0
    other.append(ev(2))
    with led.read_once():
        assert ids(led.events()) == ["run-1", "run-2"]


def test_a_compaction_inside_a_block_is_seen(tmp_path):
    led = make(tmp_path)
    led.append(ev(1))                      # compact() keeps no run_started row
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        assert led.compact() == 1
        assert led.events() == []


def test_a_compaction_inside_a_block_keeps_what_another_writer_queued(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events()                       # the hold is taken before the other writer queues
        item = queue.enqueue(other, "2026-07-13T11:00:00+00:00", "aaa", "bbb", 55, ["r1"])
        led.compact()
    assert item.id in queue.materialize_queue(other.events())
