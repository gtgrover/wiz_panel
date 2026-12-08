"""Saved timers: created on the Timers page, assigned to lights, fired later."""
import datetime

import pytest

import automation
from database import SessionLocal, SavedTimer, TimerTarget, RoomPreset

ALL_LIGHTS = ("10.0.0.1", "10.0.0.2", "10.0.0.3")
KITCHEN = ("10.0.0.1", "10.0.0.2")


def create_timer(client, targets=(), **fields):
    form = {"name": "Test", "action": "off", "when": "in", "minutes": "5", **fields, "targets": list(targets)}
    response = client.post("/timers", data=form)
    assert response.status_code == 303
    with SessionLocal() as db:
        return db.query(SavedTimer).order_by(SavedTimer.id.desc()).first().id


def load(timer_id):
    with SessionLocal() as db:
        return db.get(SavedTimer, timer_id)


def states_sent(lights):
    return sorted((ip, params["state"]) for ip, method, params in lights.sent if method == "setState")


# --- firing --------------------------------------------------------------------

def test_a_room_timer_switches_only_that_room_then_disables(client, lights, timers_created):
    timer_id = create_timer(client, targets=["room:r1"])
    (timer,) = timers_created
    assert timer.seconds == pytest.approx(300, abs=1)

    timer.fire()
    assert states_sent(lights) == [(ip, False) for ip in KITCHEN]
    assert not load(timer_id).enabled


def test_overlapping_targets_switch_each_light_once(client, lights, timers_created):
    create_timer(client, action="on", targets=["house", "room:r1", "device:10.0.0.1"])
    timers_created[0].fire()
    assert states_sent(lights) == [(ip, True) for ip in ALL_LIGHTS]


def test_a_single_device_target(client, lights, timers_created):
    create_timer(client, targets=["device:10.0.0.3"])
    timers_created[0].fire()
    assert states_sent(lights) == [("10.0.0.3", False)]


def test_a_daily_timer_rearms_for_the_next_day(client, lights, timers_created):
    timer_id = create_timer(client, when="at", time_of_day="22:30", repeat_daily="true", targets=["house"])
    first_fire_at = load(timer_id).fire_at

    timers_created[0].fire()
    timer = load(timer_id)
    assert timer.enabled
    assert timer.fire_at.time() == datetime.time(22, 30)
    assert timer.fire_at > datetime.datetime.now()
    assert len(timers_created) == 2
    assert first_fire_at <= timer.fire_at


def test_a_preset_timer_applies_the_preset(client, lights, timers_created):
    lights.pilots["10.0.0.1"]["state"] = True
    client.post("/rooms/r1/presets", data={"name": "Evening"})
    with SessionLocal() as db:
        preset_id = db.query(RoomPreset).one().id
    lights.sent.clear()

    create_timer(client, action=f"preset:{preset_id}")
    timers_created[0].fire()
    # Preset state is a real bool; the old timer code sent the stored 1/-1.
    assert states_sent(lights) == [("10.0.0.1", True), ("10.0.0.2", False)]


def test_a_timer_with_nothing_assigned_does_nothing(client, lights, timers_created):
    create_timer(client)
    timers_created[0].fire()
    assert lights.sent == []


# --- managing timers -------------------------------------------------------------

def test_lights_can_be_assigned_after_creation(client, lights, timers_created):
    timer_id = create_timer(client)
    client.post(f"/timers/{timer_id}/targets", data={"targets": ["room:r2"]})
    assert automation.target_values(load(timer_id)) == {"room:r2"}

    timers_created[0].fire()
    assert states_sent(lights) == [("10.0.0.3", False)]


def test_disabling_cancels_and_enabling_rearms(client, timers_created):
    timer_id = create_timer(client, targets=["house"])
    client.post(f"/timers/{timer_id}/toggle")
    assert timers_created[0].cancelled
    assert not load(timer_id).enabled

    client.post(f"/timers/{timer_id}/toggle")
    assert load(timer_id).enabled
    assert load(timer_id).fire_at > datetime.datetime.now()
    assert len(timers_created) == 2 and not timers_created[1].cancelled


def test_deleting_cancels_and_removes_targets(client, timers_created):
    timer_id = create_timer(client, targets=["house", "room:r1"])
    client.post(f"/timers/{timer_id}/delete")
    assert timers_created[0].cancelled
    with SessionLocal() as db:
        assert db.query(SavedTimer).count() == 0
        assert db.query(TimerTarget).count() == 0


def test_a_timer_needs_a_time(client):
    response = client.post("/timers", data={"name": "x", "action": "on", "when": "at", "time_of_day": ""})
    assert response.status_code == 400


def test_the_timers_page_lists_timers(client):
    create_timer(client, name="Bedtime", targets=["room:r1"])
    page = client.get("/timers")
    assert page.status_code == 200
    assert "Bedtime" in page.text and "Kitchen" in page.text


# --- restarting ------------------------------------------------------------------

def test_startup_skips_missed_firings(home, timers_created):
    an_hour_ago = datetime.datetime.now() - datetime.timedelta(hours=1)
    tomorrow = datetime.datetime.now() + datetime.timedelta(days=1)
    with SessionLocal() as db:
        db.add_all([
            SavedTimer(id=1, name="missed once", action="off", fire_at=an_hour_ago, repeat_daily=False, enabled=True),
            SavedTimer(id=2, name="missed daily", action="off", fire_at=an_hour_ago, repeat_daily=True, enabled=True),
            SavedTimer(id=3, name="still ahead", action="off", fire_at=tomorrow, repeat_daily=False, enabled=True),
        ])
        db.commit()

    automation.arm_saved_timers()

    assert not load(1).enabled
    assert load(2).fire_at.time() == an_hour_ago.time() and load(2).fire_at > datetime.datetime.now()
    assert load(3).fire_at == tomorrow
    assert len(timers_created) == 2
