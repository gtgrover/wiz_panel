"""The in-memory timer engine that saved timers are built on."""
import datetime

import pytest

import timers


def test_a_timer_fires_once_then_forgets_itself(timers_created):
    fired = []
    timers.schedule("kitchen", timers.minutes_from_now(5), lambda: fired.append(True))
    (timer,) = timers_created
    assert timer.seconds == pytest.approx(300, abs=1)

    timer.fire()
    assert fired == [True]
    assert "kitchen" not in timers.scheduled


def test_cancel_stops_a_timer(timers_created):
    timers.schedule("kitchen", timers.minutes_from_now(5), lambda: None)
    timers.cancel("kitchen")
    assert timers_created[0].cancelled
    assert "kitchen" not in timers.scheduled


def test_scheduling_the_same_key_again_replaces_the_old_timer(timers_created):
    timers.schedule("kitchen", timers.minutes_from_now(5), lambda: None)
    timers.schedule("kitchen", timers.minutes_from_now(10), lambda: None)
    first, second = timers_created
    assert first.cancelled and not second.cancelled


def test_a_time_of_day_already_past_means_tomorrow():
    now = datetime.datetime.now()
    fire_at = timers.next_time_of_day("00:00")
    assert now < fire_at <= now + datetime.timedelta(days=1)


def test_a_pending_timer_does_not_block_shutdown():
    timers.schedule("kitchen", timers.minutes_from_now(60), lambda: None)
    try:
        assert timers.scheduled["kitchen"]["timer"].daemon
    finally:
        timers.cancel("kitchen")
