"""Characterization tests: which commands each route sends to the lights.

They pin today's behaviour so the readability refactor can't change it by
accident.
"""
import re

from database import SessionLocal, RoomPresetDB, WizDeviceDB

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


def test_room_page_controls(client, lights):
    """Each light and the room panel get the same controls, with unique ids and no inline JS or styles."""
    lights.pilots["10.0.0.1"].update(dimming=80, temp=3000)
    html = client.get("/room/r1").text

    for action in ("set_color", "set_brightness", "set_kelvin"):
        assert html.count(f'name="action" value="{action}"') == 3  # 2 lights + whole room
    assert 'id="light-1-brightness"' in html and 'value="80"' in html
    assert 'id="room-kelvin"' in html and 'value="2200"' in html

    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    assert "oninput" not in html and "<br>" not in html
    # Inline styles only to pass data to CSS (the color swatch's --color), never for layout.
    assert re.findall(r'style="(?!--)', html) == []


def test_a_newly_discovered_light_shows_a_new_badge_until_renamed(client, lights):
    with SessionLocal() as db:
        db.add(WizDeviceDB(ip="10.0.0.9", alias="Wiz-10.0.0.9", room_id="r1", is_new=True))
        db.commit()
    html = client.get("/devices").text
    assert html.count('class="badge">New<') == 1 and "WiZ light" in html

    client.post("/set_alias", data={"ip": "10.0.0.9", "alias": "Porch"})
    html = client.get("/devices").text
    assert 'class="badge">New<' not in html and "Porch" in html
