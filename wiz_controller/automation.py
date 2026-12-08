"""Saved timers: switch devices, rooms or the whole house at a set time.

Timers are stored in the database, so they survive a restart. Each enabled one
is armed with the in-memory engine in timers.py under the key ("timer", id).
"""
import datetime

import timers
from database import SessionLocal, TimerDB, TimerTargetDB, RoomPresetDB, WizDeviceDB
from rooms import apply_preset, lights_in
from wiz_control import set_state


def parse_targets(values):
    """Form checkbox values ("house", "room:<id>", "device:<ip>") -> target rows."""
    targets = []
    for value in dict.fromkeys(values):  # drop repeats, keep order
        kind, _, ref = value.partition(":")
        if kind in ("house", "room", "device"):
            targets.append(TimerTargetDB(kind=kind, ref=ref or None))
    return targets


def target_values(timer):
    """The inverse of parse_targets, so the form can tick what is assigned."""
    return {target.kind if target.kind == "house" else f"{target.kind}:{target.ref}" for target in timer.targets}


def lights_for(db, timer):
    """Expand a timer's targets into the lights they cover, each light once."""
    lights = {}
    for target in timer.targets:
        if target.kind == "house":
            found = db.query(WizDeviceDB).all()
        elif target.kind == "room":
            found = lights_in(db, target.ref)
        else:
            found = db.query(WizDeviceDB).filter_by(ip=target.ref).all()
        for light in found:
            lights.setdefault(light.ip, light)
    return list(lights.values())


def run(db, timer):
    if timer.action == "preset":
        preset = db.get(RoomPresetDB, timer.preset_id)
        if preset:
            apply_preset(preset)
        return

    turn_on = timer.action == "on"
    for light in lights_for(db, timer):
        set_state(light.ip, turn_on)
        light.state = turn_on


def fire(timer_id):
    with SessionLocal() as db:
        timer = db.get(TimerDB, timer_id)
        if not timer or not timer.enabled:
            return
        run(db, timer)
        if timer.repeat_daily:
            timer.fire_at = timers.next_at(timer.fire_at.time())
        else:
            timer.enabled = False
        db.commit()
        if timer.enabled:
            arm(timer)


def arm(timer):
    timer_id = timer.id
    timers.schedule(("timer", timer_id), timer.fire_at, lambda: fire(timer_id))


def disarm(timer_id):
    timers.cancel(("timer", timer_id))


def arm_saved_timers():
    """Arm every enabled timer at startup.

    Firings missed while the app was down are skipped, not run late: lights
    switching hours after they were meant to would be more surprising than
    useful. A daily timer moves on to its next time; a one-off is disabled.
    """
    now = datetime.datetime.now()
    with SessionLocal() as db:
        for timer in db.query(TimerDB).filter_by(enabled=True):
            if timer.fire_at <= now:
                if timer.repeat_daily:
                    timer.fire_at = timers.next_at(timer.fire_at.time())
                else:
                    timer.enabled = False
        db.commit()
        for timer in db.query(TimerDB).filter_by(enabled=True):
            arm(timer)
