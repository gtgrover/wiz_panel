# FastAPI app entry point
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from concurrent.futures import ThreadPoolExecutor

from wiz_discovery import discover_wiz_devices
from wiz_control import get_pilot, set_state, set_pilot, rgb_from_hex, hex_from_pilot
from database import SessionLocal, WizDeviceDB, RoomDB, RoomPresetDB, TimerDB
from rooms import apply_preset, lights_in, snapshot_room
import automation
import timers

@asynccontextmanager
async def lifespan(app):
    automation.arm_saved_timers()
    yield

app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
def home():
    return RedirectResponse("/rooms")

def device_details(device, pilot):
    return {
        "alias": device.alias,
        "ip": device.ip,
        "room_id": device.room_id,
        "is_new": device.is_new,
        "state": pilot.get("state", device.state),
        "color": hex_from_pilot(pilot),
        "brightness": pilot.get("dimming", ""),
        "kelvin": pilot.get("temp", ""),
        "info": pilot,
    }


@app.get("/devices", response_class=HTMLResponse)
def devices_page(request: Request):
    with SessionLocal() as db:
        device_rows = db.query(WizDeviceDB).all()
        room_names = {room.room_id: room.name for room in db.query(RoomDB).all()}

    with ThreadPoolExecutor(max_workers=16) as executor:
        pilots = executor.map(get_pilot, (device.ip for device in device_rows))
        device_list = [device_details(device, pilot) for device, pilot in zip(device_rows, pilots)]

    return templates.TemplateResponse("devices.html", {
        "request": request, "devices": device_list, "room_names": room_names,
    })


@app.get("/dashboard", include_in_schema=False)
@app.get("/status", include_in_schema=False)
def legacy_devices_page():
    return RedirectResponse("/devices")


@app.post("/discover")
def discover():
    discover_wiz_devices()
    return RedirectResponse("/devices", status_code=303)

@app.post("/set_alias")
def set_alias(ip: str = Form(...), alias: str = Form(...)):
    with SessionLocal() as db:
        device = db.query(WizDeviceDB).filter_by(ip=ip).first()
        if device:
            device.alias = alias
            device.is_new = False  # Mark as not new after renaming
            db.commit()
    return RedirectResponse("/devices", status_code=303)

@app.post("/toggle_power")
def toggle_power(request: Request, ip: str = Form(...), view: str = Form("devices")):
    destination = "/devices"
    with SessionLocal() as db:
        device = db.query(WizDeviceDB).filter_by(ip=ip).first()
        if device:
            pilot = get_pilot(ip)
            new_state = not pilot.get("state", device.state)
            set_state(ip, new_state)
            device.state = new_state
            db.commit()
            if view == "room" and device.room_id:
                destination = request.url_for("room_detail", room_id=device.room_id).path
    return RedirectResponse(destination, status_code=303)

@app.get("/rooms", response_class=HTMLResponse)
def rooms(request: Request):
    with SessionLocal() as db:
        rooms = db.query(RoomDB).all()
        room_states = {}
        devices = db.query(WizDeviceDB).filter(WizDeviceDB.room_id.in_(
            [room.room_id for room in rooms]
        )).all()

    with ThreadPoolExecutor(max_workers=16) as executor:
        pilots = executor.map(get_pilot, (device.ip for device in devices))
        for device, pilot in zip(devices, pilots):
            room_states.setdefault(device.room_id, False)
            if pilot.get("state", device.state):
                room_states[device.room_id] = True

    return templates.TemplateResponse("rooms.html", {
        "request": request, "rooms": rooms, "room_states": room_states,
    })

@app.get("/room/{room_id}", response_class=HTMLResponse)
def room_detail(request: Request, room_id: str):
    with SessionLocal() as db:
        room = db.query(RoomDB).filter_by(room_id=room_id).first()
        devices_db = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
        presets = db.query(RoomPresetDB).filter_by(room_id=room_id).all()
    devices = [device_details(device, get_pilot(device.ip)) for device in devices_db]
    return templates.TemplateResponse("room.html", {"request": request, "room": room, "devices": devices, "presets": presets})

@app.post("/room/rename")
def rename_room(room_id: str = Form(...), name: str = Form(...)):
    with SessionLocal() as db:
        room = db.query(RoomDB).filter_by(room_id=room_id).first()
        if room:
            room.name = name
            db.commit()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/control")
def room_control(ip: str = Form(...), action: str = Form(...), room_id: str = Form(...), color: str = Form(None), brightness: str = Form(None), kelvin: str = Form(None)):
    with SessionLocal() as db:
        device = db.query(WizDeviceDB).filter_by(ip=ip).first()
        if device:
            if action == "on":
                set_state(ip, True)
                device.state = True
            elif action == "off":
                set_state(ip, False)
                device.state = False
            elif action == "set_color" and color:
                set_pilot(ip, **rgb_from_hex(color))
            elif action == "set_brightness" and brightness:
                set_pilot(ip, dimming=int(brightness))
            elif action == "set_kelvin" and kelvin:
                set_pilot(ip, temp=int(kelvin))
            db.commit()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/control_all")
def room_control_all(room_id: str = Form(...), action: str = Form(...), color: str = Form(None), brightness: str = Form(None), kelvin: str = Form(None), view: str = Form("room")):
    with SessionLocal() as db:
        for device in lights_in(db, room_id):
            if action in ("on", "off"):
                state = action == "on"
                set_state(device.ip, state)
                device.state = state
            elif action == "set_color" and color:
                set_pilot(device.ip, **rgb_from_hex(color))
            elif action == "set_brightness" and brightness:
                set_pilot(device.ip, dimming=int(brightness))
            elif action == "set_kelvin" and kelvin:
                set_pilot(device.ip, temp=int(kelvin))
        db.commit()
    if view == "rooms":
        return RedirectResponse("/rooms", status_code=303)
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/save_preset")
def save_room_preset(room_id: str, name: str = Form(...)):
    with SessionLocal() as db:
        db.add(RoomPresetDB(room_id=room_id, name=name, settings=snapshot_room(db, room_id)))
        db.commit()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/apply_preset")
def apply_room_preset(room_id: str, preset_id: int = Form(...)):
    with SessionLocal() as db:
        preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
        if preset:
            apply_preset(preset)
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/delete_preset")
def delete_room_preset(room_id: str, preset_id: int = Form(...)):
    with SessionLocal() as db:
        preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
        if preset:
            db.delete(preset)
            db.commit()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/update_preset")
def update_room_preset(room_id: str, preset_id: int = Form(...)):
    with SessionLocal() as db:
        preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
        if preset:
            preset.settings = snapshot_room(db, room_id)
            db.commit()
    return RedirectResponse(f"/room/{room_id}", status_code=303)


@app.get("/timers", response_class=HTMLResponse)
def timers_page(request: Request):
    with SessionLocal() as db:
        saved = db.query(TimerDB).order_by(TimerDB.enabled.desc(), TimerDB.fire_at).all()
        rooms = db.query(RoomDB).order_by(RoomDB.name).all()
        lights = db.query(WizDeviceDB).order_by(WizDeviceDB.alias).all()
        presets = db.query(RoomPresetDB).all()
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
    if when == "in" and minutes.isdigit():
        fire_at, repeat_daily = timers.minutes_from_now(int(minutes)), False
    elif when == "at" and time_of_day:
        fire_at = timers.next_time_of_day(time_of_day)
    else:
        raise HTTPException(400, "Choose a number of minutes or a time of day.")

    action, _, preset_id = action.partition(":")  # "on", "off" or "preset:<id>"
    timer = TimerDB(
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
        timer = db.get(TimerDB, timer_id)
        if timer:
            timer.targets = automation.parse_targets(targets)
            db.commit()
    return RedirectResponse("/timers", status_code=303)

@app.post("/timers/{timer_id}/toggle")
def toggle_timer(timer_id: int):
    with SessionLocal() as db:
        timer = db.get(TimerDB, timer_id)
        if timer:
            timer.enabled = not timer.enabled
            if timer.enabled:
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
        timer = db.get(TimerDB, timer_id)
        if timer:
            db.delete(timer)
            db.commit()
    return RedirectResponse("/timers", status_code=303)
