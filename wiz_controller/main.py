"""WiZ Panel: a small web app for WiZ lights on the local network.

Pages render on the server; every button is a plain form POST that redirects
back to a page (post/redirect/get), so the app needs no client-side state.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import automation
import timers
from database import SessionLocal, Device, Room, RoomPreset, SavedTimer, create_tables
from rooms import apply_preset, lights_in, snapshot_room
from wiz_control import get_pilot, set_state, set_pilot, rgb_from_hex, hex_from_pilot
import wiz_discovery
from wiz_discovery import default_alias

# Asking a light for its status waits up to 2 s if it is offline, so pages ask
# every light at once instead of one after another.
STATUS_WORKERS = 16


@asynccontextmanager
async def lifespan(app):
    create_tables()
    automation.arm_saved_timers()
    yield

app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")


def device_details(device, pilot):
    """What the device templates need: the saved row merged with the light's live pilot."""
    has_default_name = device.alias == default_alias(device.ip)
    return {
        "alias": device.alias,
        "label": "WiZ light" if has_default_name else device.alias,
        "show_new_badge": device.is_new and has_default_name,
        "ip": device.ip,
        "room_id": device.room_id,
        "state": pilot.get("state", device.state),
        "color": hex_from_pilot(pilot),
        "brightness": pilot.get("dimming", ""),
        "kelvin": pilot.get("temp", ""),
        "info": pilot,
    }


def live_pilots(devices):
    with ThreadPoolExecutor(max_workers=STATUS_WORKERS) as executor:
        return list(executor.map(get_pilot, (device.ip for device in devices)))


def control_light(ip, action, color, brightness, kelvin):
    """Send one control-form action to a light. Returns its new on/off state, if that changed."""
    if action in ("on", "off"):
        set_state(ip, action == "on")
        return action == "on"
    if action == "set_color" and color:
        set_pilot(ip, **rgb_from_hex(color))
    elif action == "set_brightness" and brightness:
        set_pilot(ip, dimming=int(brightness))
    elif action == "set_kelvin" and kelvin:
        set_pilot(ip, temp=int(kelvin))
    return None


# --- Devices ---------------------------------------------------------------------

@app.get("/")
def home():
    return RedirectResponse("/rooms")


@app.get("/devices", response_class=HTMLResponse)
def devices_page(request: Request):
    with SessionLocal() as db:
        devices = db.query(Device).all()
        room_names = {room.room_id: room.name for room in db.query(Room).all()}
    details = [device_details(device, pilot) for device, pilot in zip(devices, live_pilots(devices))]
    return templates.TemplateResponse("devices.html", {
        "request": request, "devices": details, "room_names": room_names,
    })


@app.get("/dashboard", include_in_schema=False)
@app.get("/status", include_in_schema=False)
def legacy_devices_page():
    return RedirectResponse("/devices")


@app.post("/devices/discover")
def discover():
    replies = wiz_discovery.scan()  # listens for a couple of seconds; no session open meanwhile
    with SessionLocal() as db:
        wiz_discovery.save_new_lights(db, replies)
    return RedirectResponse("/devices", status_code=303)


@app.post("/devices/{ip}/rename")
def rename_device(ip: str, alias: str = Form(...)):
    with SessionLocal() as db:
        device = db.query(Device).filter_by(ip=ip).first()
        if device:
            device.alias = alias
            device.is_new = False
            db.commit()
    return RedirectResponse("/devices", status_code=303)


@app.post("/devices/{ip}/toggle")
def toggle_device(request: Request, ip: str, view: str = Form("devices")):
    destination = "/devices"
    with SessionLocal() as db:
        device = db.query(Device).filter_by(ip=ip).first()
        if device:
            # Ask the light: someone may have switched it at the wall or in the WiZ app.
            new_state = not get_pilot(ip).get("state", device.state)
            set_state(ip, new_state)
            device.state = new_state
            db.commit()
            if view == "room" and device.room_id:
                destination = request.url_for("room_detail", room_id=device.room_id).path
    return RedirectResponse(destination, status_code=303)


# --- Rooms -----------------------------------------------------------------------

@app.get("/rooms", response_class=HTMLResponse)
def rooms_page(request: Request):
    with SessionLocal() as db:
        rooms = db.query(Room).all()
        lights = db.query(Device).filter(Device.room_id.in_([room.room_id for room in rooms])).all()

    # A room counts as on if any of its lights is on. Rooms with no lights are left out,
    # which the template uses to disable their power button.
    room_is_on = {}
    for light, pilot in zip(lights, live_pilots(lights)):
        is_on = bool(pilot.get("state", light.state))
        room_is_on[light.room_id] = room_is_on.get(light.room_id, False) or is_on

    return templates.TemplateResponse("rooms.html", {
        "request": request, "rooms": rooms, "room_states": room_is_on,
    })


@app.get("/room/{room_id}", include_in_schema=False)
def legacy_room_page(room_id: str):
    return RedirectResponse(f"/rooms/{room_id}")


@app.get("/rooms/{room_id}", response_class=HTMLResponse)
def room_detail(request: Request, room_id: str):
    with SessionLocal() as db:
        room = db.query(Room).filter_by(room_id=room_id).first()
        lights = lights_in(db, room_id)
        presets = db.query(RoomPreset).filter_by(room_id=room_id).all()
    details = [device_details(light, pilot) for light, pilot in zip(lights, live_pilots(lights))]
    return templates.TemplateResponse("room.html", {
        "request": request, "room": room, "devices": details, "presets": presets,
    })


@app.post("/rooms/{room_id}/rename")
def rename_room(room_id: str, name: str = Form(...)):
    with SessionLocal() as db:
        room = db.query(Room).filter_by(room_id=room_id).first()
        if room:
            room.name = name
            db.commit()
    return RedirectResponse(f"/rooms/{room_id}", status_code=303)


@app.post("/devices/{ip}/control")
def control_device(
    ip: str,
    action: str = Form(...),
    color: str = Form(None),
    brightness: str = Form(None),
    kelvin: str = Form(None),
):
    with SessionLocal() as db:
        device = db.query(Device).filter_by(ip=ip).first()
        if device:
            new_state = control_light(ip, action, color, brightness, kelvin)
            if new_state is not None:
                device.state = new_state
                db.commit()
        room_id = device.room_id if device else None
    return RedirectResponse(f"/rooms/{room_id}" if room_id else "/devices", status_code=303)


@app.post("/rooms/{room_id}/control")
def control_room(
    room_id: str,
    action: str = Form(...),
    color: str = Form(None),
    brightness: str = Form(None),
    kelvin: str = Form(None),
    view: str = Form("room"),
):
    with SessionLocal() as db:
        for light in lights_in(db, room_id):
            new_state = control_light(light.ip, action, color, brightness, kelvin)
            if new_state is not None:
                light.state = new_state
        db.commit()
    return RedirectResponse("/rooms" if view == "rooms" else f"/rooms/{room_id}", status_code=303)


# --- Presets ---------------------------------------------------------------------

def find_preset(db, room_id, preset_id):
    return db.query(RoomPreset).filter_by(id=preset_id, room_id=room_id).first()


@app.post("/rooms/{room_id}/presets")
def save_room_preset(room_id: str, name: str = Form(...)):
    with SessionLocal() as db:
        db.add(RoomPreset(room_id=room_id, name=name, settings=snapshot_room(db, room_id)))
        db.commit()
    return RedirectResponse(f"/rooms/{room_id}", status_code=303)


@app.post("/rooms/{room_id}/presets/{preset_id}/apply")
def apply_room_preset(room_id: str, preset_id: int):
    with SessionLocal() as db:
        preset = find_preset(db, room_id, preset_id)
        if preset:
            apply_preset(preset)
    return RedirectResponse(f"/rooms/{room_id}", status_code=303)


@app.post("/rooms/{room_id}/presets/{preset_id}/update")
def update_room_preset(room_id: str, preset_id: int):
    with SessionLocal() as db:
        preset = find_preset(db, room_id, preset_id)
        if preset:
            preset.settings = snapshot_room(db, room_id)
            db.commit()
    return RedirectResponse(f"/rooms/{room_id}", status_code=303)


@app.post("/rooms/{room_id}/presets/{preset_id}/delete")
def delete_room_preset(room_id: str, preset_id: int):
    with SessionLocal() as db:
        preset = find_preset(db, room_id, preset_id)
        if preset:
            db.delete(preset)
            db.commit()
    return RedirectResponse(f"/rooms/{room_id}", status_code=303)


# --- Timers ----------------------------------------------------------------------

@app.get("/timers", response_class=HTMLResponse)
def timers_page(request: Request):
    with SessionLocal() as db:
        saved = db.query(SavedTimer).order_by(SavedTimer.enabled.desc(), SavedTimer.fire_at).all()
        rooms = db.query(Room).order_by(Room.name).all()
        lights = db.query(Device).order_by(Device.alias).all()
        presets = db.query(RoomPreset).all()
    return templates.TemplateResponse("timers.html", {
        "request": request,
        "timers": saved,
        "assigned": {timer.id: automation.target_values(timer) for timer in saved},
        "rooms": rooms,
        "room_names": {room.room_id: room.name for room in rooms},
        "lights": lights,
        "light_names": {light.ip: light.alias for light in lights},
        "presets": presets,
        "preset_names": {preset.id: preset.name for preset in presets},
    })


@app.post("/timers")
def create_timer(
    name: str = Form(...),
    action: str = Form(...),
    when: str = Form(...),
    minutes: str = Form(""),
    time_of_day: str = Form(""),
    repeat_daily: bool = Form(False),
    targets: list[str] = Form([]),
):
    # The form sends both time fields; "when" says which one the user meant.
    if when == "in" and minutes.isdigit():
        fire_at = timers.minutes_from_now(int(minutes))
        repeat_daily = False  # "every day, in 20 minutes" has no meaning
    elif when == "at" and time_of_day:
        fire_at = timers.next_time_of_day(time_of_day)
    else:
        raise HTTPException(400, "Choose a number of minutes or a time of day.")

    action, _, preset_id = action.partition(":")  # "on", "off" or "preset:<id>"
    timer = SavedTimer(
        name=name,
        action=action,
        preset_id=int(preset_id) if preset_id else None,
        fire_at=fire_at,
        repeat_daily=repeat_daily,
        targets=automation.parse_targets(targets),
    )
    with SessionLocal() as db:
        db.add(timer)
        db.commit()
        automation.arm(timer)
    return RedirectResponse("/timers", status_code=303)


@app.post("/timers/{timer_id}/targets")
def assign_timer(timer_id: int, targets: list[str] = Form([])):
    with SessionLocal() as db:
        timer = db.get(SavedTimer, timer_id)
        if timer:
            timer.targets = automation.parse_targets(targets)
            db.commit()
    return RedirectResponse("/timers", status_code=303)


@app.post("/timers/{timer_id}/toggle")
def toggle_timer(timer_id: int):
    with SessionLocal() as db:
        timer = db.get(SavedTimer, timer_id)
        if timer:
            timer.enabled = not timer.enabled
            if timer.enabled:
                # Its last time has likely passed; keep the clock time and move to its next occurrence.
                timer.fire_at = timers.next_at(timer.fire_at.time())
                db.commit()
                automation.arm(timer)
            else:
                db.commit()
                automation.disarm(timer_id)
    return RedirectResponse("/timers", status_code=303)


@app.post("/timers/{timer_id}/delete")
def delete_timer(timer_id: int):
    automation.disarm(timer_id)
    with SessionLocal() as db:
        timer = db.get(SavedTimer, timer_id)
        if timer:
            db.delete(timer)
            db.commit()
    return RedirectResponse("/timers", status_code=303)
