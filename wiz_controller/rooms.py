"""Room-level actions, shared by the web routes and the timers."""
from database import Device
from wiz_control import get_pilot, set_state, set_pilot


def lights_in(db, room_id):
    return db.query(Device).filter_by(room_id=room_id).all()


def snapshot_room(db, room_id):
    """Capture every light's current settings as a preset's ``settings`` list."""
    settings = []
    for light in lights_in(db, room_id):
        pilot = get_pilot(light.ip)
        settings.append({
            "ip": light.ip,
            "alias": light.alias,
            "state": bool(pilot.get("state", light.state)),
            "color": [pilot.get("r", 0), pilot.get("g", 0), pilot.get("b", 0)],
            "brightness": pilot.get("dimming"),
            "kelvin": pilot.get("temp"),
        })
    return settings


def apply_preset(preset):
    for setting in preset.settings:
        ip = setting["ip"]
        if not is_on(setting["state"]):
            # A WiZ light switches itself on when it receives new settings,
            # so a light saved as off gets "off" and nothing else.
            set_state(ip, False)
            continue

        set_state(ip, True)
        pilot = {}
        if setting.get("color"):
            r, g, b = setting["color"]
            pilot.update(r=r, g=g, b=b)
        if setting.get("brightness"):
            pilot["dimming"] = int(setting["brightness"])
        if setting.get("kelvin"):
            pilot["temp"] = int(setting["kelvin"])
        if pilot:
            set_pilot(ip, **pilot)


def is_on(stored_state):
    """Presets saved before Dec 2026 stored on/off as 1/-1; newer ones store a bool.

    True == 1 in Python, so one comparison reads both formats.
    """
    return stored_state == 1
