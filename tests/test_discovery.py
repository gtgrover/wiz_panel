"""Discovery: lights that answer the broadcast are saved, along with their rooms."""
import json
import socket

import wiz_discovery
from database import SessionLocal, WizDeviceDB, RoomDB


class FakeBroadcastSocket:
    """Replays canned replies to the discovery broadcast, then times out."""

    def __init__(self, replies):
        self.replies = list(replies)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def setsockopt(self, *args):
        pass

    def settimeout(self, seconds):
        pass

    def sendto(self, message, address):
        pass

    def recvfrom(self, size):
        if not self.replies:
            raise socket.timeout
        ip, room_id = self.replies.pop(0)
        return json.dumps({"result": {"roomId": room_id}}).encode(), (ip, 38899)


def test_discovery_saves_new_lights_and_rooms(home, monkeypatch):
    replies = [("10.0.0.9", "r9"), ("10.0.0.9", "r9"), ("10.0.0.1", "r1")]
    monkeypatch.setattr(wiz_discovery.socket, "socket", lambda *args: FakeBroadcastSocket(replies))

    found = wiz_discovery.discover_wiz_devices()

    assert [light["ip"] for light in found] == ["10.0.0.9", "10.0.0.1"]
    with SessionLocal() as db:
        new_light = db.query(WizDeviceDB).filter_by(ip="10.0.0.9").one()
        assert (new_light.alias, new_light.room_id, new_light.is_new) == ("Wiz-10.0.0.9", "r9", True)
        assert db.query(RoomDB).filter_by(room_id="r9").one().name == "Room r9"
        assert db.query(WizDeviceDB).filter_by(ip="10.0.0.1").one().alias == "Sink"  # existing light untouched
