"""Characterization tests: which commands each route sends to the lights.

They pin today's behaviour so the readability refactor can't change it by
accident. The one exception is marked: presets fired by a timer must send a
real on/off boolean, which the original code got wrong.
"""
import pytest

import timers as timers_module
from database import SessionLocal, RoomPresetDB

KITCHEN = ("10.0.0.1", "10.0.0.2")


def preset_id(name):
    with SessionLocal() as db:
        return db.query(RoomPresetDB).filter_by(name=name).one().id


# --- pages -------------------------------------------------------------------

def test_pages_render(client):
    for path in ("/rooms", "/room/r1", "/devices"):
        assert client.get(path).status_code == 200, path


# --- single light ------------------------------------------------------------

def test_room_control_turns_one_light_on(client, lights):
    response = client.post("/room/control", data={"ip": "10.0.0.1", "action": "on", "room_id": "r1"})
    assert response.status_code == 303
    assert response.headers["location"] == "/room/r1"
    assert lights.sent == [("10.0.0.1", "setState", {"state": True})]


def test_room_control_parses_hex_color(client, lights):
    client.post("/room/control", data={"ip": "10.0.0.1", "action": "set_color", "room_id": "r1", "color": "#ff8000"})
    assert lights.sent == [("10.0.0.1", "setPilot", {"r": 255, "g": 128, "b": 0})]


def test_room_control_brightness_and_kelvin(client, lights):
    client.post("/room/control", data={"ip": "10.0.0.1", "action": "set_brightness", "room_id": "r1", "brightness": "40"})
    client.post("/room/control", data={"ip": "10.0.0.1", "action": "set_kelvin", "room_id": "r1", "kelvin": "4000"})
    assert lights.sent == [
        ("10.0.0.1", "setPilot", {"dimming": 40}),
        ("10.0.0.1", "setPilot", {"temp": 4000}),
    ]


def test_toggle_power_flips_live_state(client, lights):
    lights.pilots["10.0.0.1"]["state"] = True
    response = client.post("/toggle_power", data={"ip": "10.0.0.1", "view": "room"})
    assert response.headers["location"] == "/room/r1"
    assert lights.sent == [("10.0.0.1", "setState", {"state": False})]


# --- whole room --------------------------------------------------------------

def test_room_control_all_reaches_only_that_room(client, lights):
    client.post("/room/control_all", data={"room_id": "r1", "action": "set_brightness", "brightness": "75"})
    assert sorted(lights.sent) == [
        ("10.0.0.1", "setPilot", {"dimming": 75}),
        ("10.0.0.2", "setPilot", {"dimming": 75}),
    ]


def test_room_control_all_from_rooms_page_returns_there(client, lights):
    response = client.post("/room/control_all", data={"room_id": "r1", "action": "on", "view": "rooms"})
    assert response.headers["location"] == "/rooms"
    assert sorted(lights.sent) == [(ip, "setState", {"state": True}) for ip in KITCHEN]


def test_all_off(client, lights):
    client.post("/room/r1/all_off")
    assert sorted(lights.sent) == [(ip, "setState", {"state": False}) for ip in KITCHEN]


# --- presets -----------------------------------------------------------------

def save_evening_preset(client, lights):
    lights.pilots["10.0.0.1"].update(state=True, r=10, g=20, b=30, dimming=80, temp=3000)
    client.post("/room/r1/save_preset", data={"name": "Evening"})
    lights.sent.clear()
    return preset_id("Evening")


def test_apply_preset_restores_saved_state(client, lights):
    evening = save_evening_preset(client, lights)
    client.post("/room/r1/apply_preset", data={"preset_id": evening})
    assert lights.commands_for("10.0.0.1") == [
        ("setState", {"state": True}),
        ("setPilot", {"r": 10, "g": 20, "b": 30, "dimming": 80, "temp": 3000}),
    ]
    assert lights.commands_for("10.0.0.2")[0] == ("setState", {"state": False})


def test_update_preset_takes_a_fresh_snapshot(client, lights):
    evening = save_evening_preset(client, lights)
    lights.pilots["10.0.0.1"]["dimming"] = 20
    client.post("/room/r1/update_preset", data={"preset_id": evening})
    client.post("/room/r1/apply_preset", data={"preset_id": evening})
    assert ("setPilot", {"r": 10, "g": 20, "b": 30, "dimming": 20, "temp": 3000}) in lights.commands_for("10.0.0.1")


def test_delete_preset(client, lights):
    evening = save_evening_preset(client, lights)
    client.post("/room/r1/delete_preset", data={"preset_id": evening})
    with SessionLocal() as db:
        assert db.query(RoomPresetDB).count() == 0


# --- timers ------------------------------------------------------------------

def test_all_off_timer_fires_then_forgets_itself(client, lights, timers):
    client.post("/room/r1/all_off_timer", data={"minutes": 5})
    (timer,) = timers
    assert timer.seconds == pytest.approx(300, abs=1)
    assert lights.sent == []

    timer.fire()
    assert sorted(lights.sent) == [(ip, "setState", {"state": False}) for ip in KITCHEN]
    assert ("r1", "all_off") not in timers_module.scheduled


def test_all_off_timer_at_a_past_time_rolls_to_tomorrow(client, timers):
    client.post("/room/r1/all_off_timer_at", data={"timeofday": "00:00"})
    (timer,) = timers
    assert 0 < timer.seconds <= 24 * 60 * 60


def test_clearing_a_timer_cancels_it(client, timers):
    client.post("/room/r1/all_off_timer", data={"minutes": 5})
    client.post("/room/r1/all_off_timer_clear")
    assert timers[0].cancelled
    assert ("r1", "all_off") not in timers_module.scheduled


def test_setting_a_timer_again_replaces_the_old_one(client, timers):
    """Fixed bug: the old timer used to keep running, invisible to the UI."""
    client.post("/room/r1/all_off_timer", data={"minutes": 5})
    client.post("/room/r1/all_off_timer", data={"minutes": 10})
    first, second = timers
    assert first.cancelled and not second.cancelled


def test_preset_timer_sends_boolean_state(client, lights, timers):
    """Fixed bug: the timer copies used to send the stored 1/-1 as the state."""
    evening = save_evening_preset(client, lights)
    client.post("/room/r1/preset_timer", data={"preset_id": evening, "minutes": 1})
    client.post("/room/r1/preset_timer_at", data={"preset_id": evening, "timeofday": "00:00"})
    for timer in timers:
        lights.sent.clear()
        timer.fire()
        assert lights.commands_for("10.0.0.1")[0] == ("setState", {"state": True})
        assert lights.commands_for("10.0.0.2")[0] == ("setState", {"state": False})
