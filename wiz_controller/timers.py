"""One-shot timers, kept in memory and keyed so the UI can show or cancel them.

Keys are any hashable label for what the timer controls, e.g. ("timer", 3).
Saved timers (automation.py) are built on this and re-armed at startup.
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
    timer.daemon = True  # a pending timer must not keep the app alive at shutdown
    scheduled[key] = {"timer": timer, "time": fire_at}
    timer.start()


def cancel(key):
    entry = scheduled.pop(key, None)
    if entry:
        entry["timer"].cancel()


def minutes_from_now(minutes):
    return datetime.datetime.now() + datetime.timedelta(minutes=minutes)


def next_time_of_day(hh_mm):
    """The next moment the clock reads ``hh_mm``: today if still ahead, else tomorrow."""
    return next_at(datetime.datetime.strptime(hh_mm, "%H:%M").time())


def next_at(clock_time):
    """The next moment the clock reads ``clock_time`` (a datetime.time)."""
    now = datetime.datetime.now()
    fire_at = datetime.datetime.combine(now.date(), clock_time)
    if fire_at <= now:
        fire_at += datetime.timedelta(days=1)
    return fire_at
