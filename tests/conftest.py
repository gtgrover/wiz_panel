"""Test harness: a fake set of WiZ lights and a throwaway database.

The app imports its modules flat (``from wiz_control import ...``) and loads
templates relative to the working directory, so the tests run from inside
``wiz_controller/`` exactly as the Docker image does.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parent.parent / "wiz_controller"
os.environ["WIZ_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")
sys.path.insert(0, str(APP_DIR))
os.chdir(APP_DIR)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import timers as timers_module  # noqa: E402
from database import SessionLocal, WizDeviceDB, RoomDB, RoomPresetDB, TimerDB, TimerTargetDB, create_tables  # noqa: E402

create_tables()  # the app does this at startup, which TestClient skips here

# Modules that may hold their own reference to a network function or Timer.
PATCHABLE_MODULES = ("main", "wiz_control", "rooms", "timers", "automation")


class FakeLights:
    """Stands in for the UDP network: records commands, remembers light state."""

    def __init__(self):
        self.sent = []
        self.pilots = {}

    def send_command(self, ip, command):
        self.sent.append((ip, command["method"], command["params"]))
        self.pilots.setdefault(ip, {}).update(command["params"])

    def get_device_status(self, ip, timeout=2):
        if ip not in self.pilots:
            return None
        return {"result": dict(self.pilots[ip])}

    def commands_for(self, ip):
        return [(method, params) for sent_ip, method, params in self.sent if sent_ip == ip]


class FakeTimer:
    """Captures scheduled callbacks so a test can fire them on demand."""

    created = []

    def __init__(self, seconds, action):
        self.seconds = seconds
        self.action = action
        self.cancelled = False
        FakeTimer.created.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        self.action()


def patch_everywhere(monkeypatch, name, value):
    for module_name in PATCHABLE_MODULES:
        module = sys.modules.get(module_name)
        if module is not None and hasattr(module, name):
            monkeypatch.setattr(module, name, value)


@pytest.fixture
def lights(monkeypatch):
    fake = FakeLights()
    patch_everywhere(monkeypatch, "send_command", fake.send_command)
    patch_everywhere(monkeypatch, "get_device_status", fake.get_device_status)
    return fake


@pytest.fixture
def timers_created(monkeypatch):
    FakeTimer.created = []
    patch_everywhere(monkeypatch, "Timer", FakeTimer)
    yield FakeTimer.created
    timers_module.scheduled.clear()


@pytest.fixture
def home(lights):
    """Two rooms: 'r1' with two lights, 'r2' with one. All lights start off."""
    with SessionLocal() as db:
        for table in (TimerTargetDB, TimerDB, RoomPresetDB, WizDeviceDB, RoomDB):
            db.query(table).delete()
        db.add_all([
            RoomDB(room_id="r1", name="Kitchen"),
            RoomDB(room_id="r2", name="Hall"),
            WizDeviceDB(ip="10.0.0.1", alias="Sink", room_id="r1", is_new=False),
            WizDeviceDB(ip="10.0.0.2", alias="Table", room_id="r1", is_new=False),
            WizDeviceDB(ip="10.0.0.3", alias="Door", room_id="r2", is_new=False),
        ])
        db.commit()
    for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
        lights.pilots[ip] = {"state": False, "r": 0, "g": 0, "b": 0, "dimming": 50, "temp": 2700}
    return lights


@pytest.fixture
def client(home, timers_created):
    return TestClient(main.app, follow_redirects=False)
