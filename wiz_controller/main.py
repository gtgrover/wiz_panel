# FastAPI app entry point
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from concurrent.futures import ThreadPoolExecutor
from threading import Timer
import datetime

from wiz_discovery import discover_wiz_devices
from wiz_control import send_command, get_device_status
from models import devices, groups, WizDevice, DeviceGroup
from database import SessionLocal, WizDeviceDB, RoomDB, RoomPresetDB

app = FastAPI()
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

# In-memory timer state for scheduled actions
scheduled_timers = {
    # (room_id, 'all_off'): {'timer': Timer, 'time': datetime, 'countdown': seconds}
    # (room_id, preset_id): {'timer': Timer, 'time': datetime, 'countdown': seconds}
}

@app.get("/")
def home():
    return RedirectResponse("/rooms")

@app.get("/dashboard", response_class=HTMLResponse)
def index(request: Request):
    db = SessionLocal()
    device_objs = db.query(WizDeviceDB).all()
    room_map = {room.room_id: room.name for room in db.query(RoomDB).all()}
    devices = {}
    for dev in device_objs:
        room_name = room_map.get(dev.room_id, "") if dev.room_id else ""
        devices[dev.ip] = {
            "alias": dev.alias,
            "room_id": dev.room_id,
            "room_name": room_name,
            "is_new": dev.is_new,
            "state": dev.state
        }
    db.close()
    return templates.TemplateResponse("index.html", {"request": request, "devices": devices, "groups": groups})

@app.post("/discover")
def discover():
    found = discover_wiz_devices()
    for dev in found:
        ip = dev['ip']
        if ip not in devices:
            devices[ip] = WizDevice(ip=ip, alias=f"Wiz-{ip}")
    return RedirectResponse("/dashboard", status_code=303)

@app.post("/set_alias")
def set_alias(ip: str = Form(...), alias: str = Form(...)):
    db = SessionLocal()
    device = db.query(WizDeviceDB).filter_by(ip=ip).first()
    if device:
        device.alias = alias
        device.is_new = False  # Mark as not new after renaming
        db.commit()
    db.close()
    return RedirectResponse("/dashboard", status_code=303)

@app.post("/create_group")
def create_group(name: str = Form(...), ips: str = Form(...)):
    groups[name] = DeviceGroup(name=name, device_ips=ips.split(","))
    return RedirectResponse("/dashboard", status_code=303)

@app.post("/turn_on")
def turn_on(ip: str = Form(...)):
    send_command(ip, {"method": "setState", "params": {"state": True}})
    return RedirectResponse("/dashboard", status_code=303)

@app.post("/turn_off")
def turn_off(ip: str = Form(...)):
    send_command(ip, {"method": "setState", "params": {"state": False}})
    return RedirectResponse("/dashboard", status_code=303)

@app.post("/toggle_power")
def toggle_power(request: Request, ip: str = Form(...), view: str = Form("dashboard")):
    destination = "/status" if view == "status" else "/dashboard"
    with SessionLocal() as db:
        device = db.query(WizDeviceDB).filter_by(ip=ip).first()
        if device:
            status = get_device_status(ip)
            pilot = status.get("result", {}) if status else {}
            new_state = not pilot.get("state", device.state)
            send_command(ip, {"method": "setState", "params": {"state": new_state}})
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
        statuses = executor.map(get_device_status, (device.ip for device in devices))
        for device, status in zip(devices, statuses):
            pilot = status.get("result", {}) if status else {}
            room_states.setdefault(device.room_id, False)
            if pilot.get("state", device.state):
                room_states[device.room_id] = True

    return templates.TemplateResponse("rooms.html", {
        "request": request, "rooms": rooms, "room_states": room_states,
    })

@app.get("/room/{room_id}", response_class=HTMLResponse)
def room_detail(request: Request, room_id: str):
    db = SessionLocal()
    room = db.query(RoomDB).filter_by(room_id=room_id).first()
    devices_db = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
    presets = db.query(RoomPresetDB).filter_by(room_id=room_id).all()
    devices = []
    for dev in devices_db:
        status = get_device_status(dev.ip)
        pilot = status.get('result', {}) if status else {}
        devices.append({
            "alias": dev.alias,
            "ip": dev.ip,
            "state": pilot.get("state", dev.state),
            "color": "#{:02x}{:02x}{:02x}".format(pilot.get("r",0), pilot.get("g",0), pilot.get("b",0)),
            "brightness": pilot.get("dimming", ""),
            "kelvin": pilot.get("temp", ""),
            "info": pilot,
            "is_new": getattr(dev, "is_new", False)
        })
    # Gather timer info for all_off and each preset
    timer_info = {}
    all_off_key = (room_id, 'all_off')
    if all_off_key in scheduled_timers:
        entry = scheduled_timers[all_off_key]
        timer_info['all_off'] = {
            'time': entry['time'].strftime('%H:%M') if entry['time'] else '',
            'countdown': int(entry['countdown'])
        }
    for preset in presets:
        key = (room_id, preset.id)
        if key in scheduled_timers:
            entry = scheduled_timers[key]
            timer_info[preset.id] = {
                'time': entry['time'].strftime('%H:%M') if entry['time'] else '',
                'countdown': int(entry['countdown'])
            }
    db.close()
    return templates.TemplateResponse("room.html", {"request": request, "room": room, "devices": devices, "presets": presets, "timer_info": timer_info})

@app.post("/room/rename")
def rename_room(room_id: str = Form(...), name: str = Form(...)):
    db = SessionLocal()
    room = db.query(RoomDB).filter_by(room_id=room_id).first()
    if room:
        room.name = name
        db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/control")
def room_control(ip: str = Form(...), action: str = Form(...), room_id: str = Form(...), color: str = Form(None), brightness: str = Form(None), kelvin: str = Form(None)):
    db = SessionLocal()
    device = db.query(WizDeviceDB).filter_by(ip=ip).first()
    if device:
        if action == "on":
            send_command(ip, {"method": "setState", "params": {"state": True}})
            device.state = True
        elif action == "off":
            send_command(ip, {"method": "setState", "params": {"state": False}})
            device.state = False
        elif action == "set_color" and color:
            rgb = tuple(int(color.lstrip('#')[i:i+2], 16) for i in (0, 2, 4))
            send_command(ip, {"method": "setPilot", "params": {"r": rgb[0], "g": rgb[1], "b": rgb[2]}})
        elif action == "set_brightness" and brightness:
            send_command(ip, {"method": "setPilot", "params": {"dimming": int(brightness)}})
        elif action == "set_kelvin" and kelvin:
            send_command(ip, {"method": "setPilot", "params": {"temp": int(kelvin)}})
        db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/control_all")
def room_control_all(room_id: str = Form(...), action: str = Form(...), color: str = Form(None), brightness: str = Form(None), kelvin: str = Form(None), view: str = Form("room")):
    db = SessionLocal()
    devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
    for device in devices:
        if action in ("on", "off"):
            state = action == "on"
            send_command(device.ip, {"method": "setState", "params": {"state": state}})
            device.state = state
        elif action == "set_color" and color:
            rgb = tuple(int(color.lstrip('#')[i:i+2], 16) for i in (0, 2, 4))
            send_command(device.ip, {"method": "setPilot", "params": {"r": rgb[0], "g": rgb[1], "b": rgb[2]}})
        elif action == "set_brightness" and brightness:
            send_command(device.ip, {"method": "setPilot", "params": {"dimming": int(brightness)}})
        elif action == "set_kelvin" and kelvin:
            send_command(device.ip, {"method": "setPilot", "params": {"temp": int(kelvin)}})
    db.commit()
    db.close()
    if view == "rooms":
        return RedirectResponse("/rooms", status_code=303)
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.get("/status", response_class=HTMLResponse)
def status(request: Request):
    db = SessionLocal()
    device_objs = db.query(WizDeviceDB).all()
    devices = []
    for dev in device_objs:
        status = get_device_status(dev.ip)
        pilot = status.get('result', {}) if status else {}
        devices.append({
            "alias": dev.alias,
            "ip": dev.ip,
            "state": pilot.get("state", dev.state),
            "color": "#{:02x}{:02x}{:02x}".format(pilot.get("r",0), pilot.get("g",0), pilot.get("b",0)),
            "brightness": pilot.get("dimming", ""),
            "kelvin": pilot.get("temp", ""),
            "info": pilot
        })
    db.close()
    return templates.TemplateResponse("status.html", {"request": request, "devices": devices})

@app.post("/room/{room_id}/save_preset")
async def save_room_preset(request: Request, room_id: str, name: str = Form(...)):
    db = SessionLocal()
    devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
    from wiz_control import get_device_status
    form = await request.form()
    settings = []
    for dev in devices:
        status = get_device_status(dev.ip)
        pilot = status.get('result', {}) if status else {}
        # Store ON as 1, OFF as -1
        state_val = 1 if pilot.get("state", dev.state) in [True, 1, '1'] else -1
        settings.append({
            "ip": dev.ip,
            "alias": dev.alias,
            "state": state_val,
            "color": [pilot.get("r",0), pilot.get("g",0), pilot.get("b",0)],
            "brightness": pilot.get("dimming", ""),
            "kelvin": pilot.get("temp", "")
        })
    preset = RoomPresetDB(room_id=room_id, name=name, settings=settings)
    db.add(preset)
    db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/apply_preset")
def apply_room_preset(room_id: str, preset_id: int = Form(...)):
    db = SessionLocal()
    preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
    if preset:
        for setting in preset.settings:
            ip = setting["ip"]
            from wiz_control import send_command
            # Interpret 1 as ON, -1 as OFF
            send_command(ip, {"method": "setState", "params": {"state": True if setting["state"] == 1 else False}})
            pilot_params = {}
            if setting.get("color"):
                pilot_params["r"] = int(setting["color"][0])
                pilot_params["g"] = int(setting["color"][1])
                pilot_params["b"] = int(setting["color"][2])
            if setting.get("brightness"):
                try:
                    pilot_params["dimming"] = int(setting["brightness"])
                except Exception:
                    pass
            if setting.get("kelvin"):
                try:
                    pilot_params["temp"] = int(setting["kelvin"])
                except Exception:
                    pass
            if pilot_params:
                send_command(ip, {"method": "setPilot", "params": pilot_params})
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/delete_preset")
def delete_room_preset(room_id: str, preset_id: int = Form(...)):
    db = SessionLocal()
    preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
    if preset:
        db.delete(preset)
        db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/update_preset")
async def update_room_preset(request: Request, room_id: str, preset_id: int = Form(...)):
    db = SessionLocal()
    preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
    if preset:
        devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
        from wiz_control import get_device_status
        form = await request.form()
        settings = []
        for dev in devices:
            status = get_device_status(dev.ip)
            pilot = status.get('result', {}) if status else {}
            # Store ON as 1, OFF as -1
            state_val = 1 if pilot.get("state", dev.state) in [True, 1, '1'] else -1
            settings.append({
                "ip": dev.ip,
                "alias": dev.alias,
                "state": state_val,
                "color": [pilot.get("r",0), pilot.get("g",0), pilot.get("b",0)],
                "brightness": pilot.get("dimming", ""),
                "kelvin": pilot.get("temp", "")
            })
        preset.settings = settings
        db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/all_off")
def all_off(room_id: str):
    db = SessionLocal()
    devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
    for dev in devices:
        send_command(dev.ip, {"method": "setState", "params": {"state": False}})
        dev.state = False
    db.commit()
    db.close()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/all_off_timer")
def all_off_timer(room_id: str, minutes: int = Form(...)):
    def turn_all_off():
        db = SessionLocal()
        devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
        for dev in devices:
            send_command(dev.ip, {"method": "setState", "params": {"state": False}})
            dev.state = False
        db.commit()
        db.close()
        scheduled_timers.pop((room_id, 'all_off'), None)
    t = Timer(minutes * 60, turn_all_off)
    t.start()
    scheduled_timers[(room_id, 'all_off')] = {
        'timer': t,
        'time': datetime.datetime.now() + datetime.timedelta(minutes=minutes),
        'countdown': minutes * 60
    }
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/all_off_timer_at")
def all_off_timer_at(room_id: str, timeofday: str = Form(...)):
    now = datetime.datetime.now()
    target = datetime.datetime.combine(now.date(), datetime.datetime.strptime(timeofday, "%H:%M").time())
    if target < now:
        target += datetime.timedelta(days=1)
    seconds = (target - now).total_seconds()
    def turn_all_off():
        db = SessionLocal()
        devices = db.query(WizDeviceDB).filter_by(room_id=room_id).all()
        for dev in devices:
            send_command(dev.ip, {"method": "setState", "params": {"state": False}})
            dev.state = False
        db.commit()
        db.close()
        scheduled_timers.pop((room_id, 'all_off'), None)
    t = Timer(seconds, turn_all_off)
    t.start()
    scheduled_timers[(room_id, 'all_off')] = {
        'timer': t,
        'time': target,
        'countdown': seconds
    }
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/all_off_timer_clear")
def all_off_timer_clear(room_id: str):
    entry = scheduled_timers.pop((room_id, 'all_off'), None)
    if entry and entry['timer']:
        entry['timer'].cancel()
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/preset_timer")
def preset_timer(room_id: str, preset_id: int = Form(...), minutes: int = Form(...)):
    def apply_preset():
        db = SessionLocal()
        preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
        if preset:
            for setting in preset.settings:
                ip = setting["ip"]
                send_command(ip, {"method": "setState", "params": {"state": setting["state"]}})
                pilot_params = {}
                if setting.get("color"):
                    pilot_params["r"] = int(setting["color"][0])
                    pilot_params["g"] = int(setting["color"][1])
                    pilot_params["b"] = int(setting["color"][2])
                if setting.get("brightness"):
                    try:
                        pilot_params["dimming"] = int(setting["brightness"])
                    except Exception:
                        pass
                if setting.get("kelvin"):
                    try:
                        pilot_params["temp"] = int(setting["kelvin"])
                    except Exception:
                        pass
                if pilot_params:
                    send_command(ip, {"method": "setPilot", "params": pilot_params})
        db.close()
        scheduled_timers.pop((room_id, preset_id), None)
    t = Timer(minutes * 60, apply_preset)
    t.start()
    scheduled_timers[(room_id, preset_id)] = {
        'timer': t,
        'time': datetime.datetime.now() + datetime.timedelta(minutes=minutes),
        'countdown': minutes * 60
    }
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/preset_timer_at")
def preset_timer_at(room_id: str, preset_id: int = Form(...), timeofday: str = Form(...)):
    now = datetime.datetime.now()
    target = datetime.datetime.combine(now.date(), datetime.datetime.strptime(timeofday, "%H:%M").time())
    if target < now:
        target += datetime.timedelta(days=1)
    seconds = (target - now).total_seconds()
    def apply_preset():
        db = SessionLocal()
        preset = db.query(RoomPresetDB).filter_by(id=preset_id, room_id=room_id).first()
        if preset:
            for setting in preset.settings:
                ip = setting["ip"]
                send_command(ip, {"method": "setState", "params": {"state": setting["state"]}})
                pilot_params = {}
                if setting.get("color"):
                    pilot_params["r"] = int(setting["color"][0])
                    pilot_params["g"] = int(setting["color"][1])
                    pilot_params["b"] = int(setting["color"][2])
                if setting.get("brightness"):
                    try:
                        pilot_params["dimming"] = int(setting["brightness"])
                    except Exception:
                        pass
                if setting.get("kelvin"):
                    try:
                        pilot_params["temp"] = int(setting["kelvin"])
                    except Exception:
                        pass
                if pilot_params:
                    send_command(ip, {"method": "setPilot", "params": pilot_params})
        db.close()
        scheduled_timers.pop((room_id, preset_id), None)
    t = Timer(seconds, apply_preset)
    t.start()
    scheduled_timers[(room_id, preset_id)] = {
        'timer': t,
        'time': target,
        'countdown': seconds
    }
    return RedirectResponse(f"/room/{room_id}", status_code=303)

@app.post("/room/{room_id}/preset_timer_clear")
def preset_timer_clear(room_id: str, preset_id: int = Form(...)):
    entry = scheduled_timers.pop((room_id, preset_id), None)
    if entry and entry['timer']:
        entry['timer'].cancel()
    return RedirectResponse(f"/room/{room_id}", status_code=303)
