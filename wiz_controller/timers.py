"""One-shot timers, kept in memory and keyed so the UI can show or cancel them.

Keys are any hashable label for what the timer controls, e.g. (room_id, "all_off").
"""
import datetime
from threading import Timer

scheduled = {}  # key -> {"timer": Timer, "time": datetime when it fires}


def schedule(key, fire_at, action):
    """Run ``action`` at ``fire_at``, replacing any timer already under ``key``."""
    cancel(key)

    def run():
        scheduled.pop(key, None)
        action()

    seconds = (fire_at - datetime.datetime.now()).total_seconds()
    timer = Timer(seconds, run)
    scheduled[key] = {"timer": timer, "time": fire_at}
    timer.start()


def cancel(key):
    entry = scheduled.pop(key, None)
    if entry:
        entry["timer"].cancel()


def describe(key):
    """{'time': 'HH:MM', 'countdown': seconds left} for the template, or None."""
    entry = scheduled.get(key)
    if not entry:
        return None
    seconds_left = (entry["time"] - datetime.datetime.now()).total_seconds()
    return {"time": entry["time"].strftime("%H:%M"), "countdown": max(0, int(seconds_left))}


def minutes_from_now(minutes):
    return datetime.datetime.now() + datetime.timedelta(minutes=minutes)


def next_time_of_day(hh_mm):
    """The next moment the clock reads ``hh_mm``: today if still ahead, else tomorrow."""
    now = datetime.datetime.now()
    clock_time = datetime.datetime.strptime(hh_mm, "%H:%M").time()
    fire_at = datetime.datetime.combine(now.date(), clock_time)
    if fire_at < now:
        fire_at += datetime.timedelta(days=1)
    return fire_at
