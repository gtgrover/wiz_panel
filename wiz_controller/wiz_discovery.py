"""Find WiZ lights by broadcasting on the local network, and save new ones.

Scanning and saving are separate steps: scan() only listens, save_new_lights()
only writes, so each can be read (and tested) on its own.
"""
import json
import socket

from database import WizDeviceDB, RoomDB
from wiz_control import WIZ_PORT


def default_alias(ip):
    """The name a light gets when discovered; the UI treats it as "not named yet"."""
    return f"Wiz-{ip}"


def scan(timeout=2):
    """Broadcast a getSystemConfig request and collect replies until ``timeout`` seconds pass quietly.

    Returns {ip: reply}. A light that answers more than once is listed once.
    """
    message = json.dumps({"method": "getSystemConfig", "params": {}}).encode()
    replies = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp_socket.settimeout(timeout)
        udp_socket.sendto(message, ("255.255.255.255", WIZ_PORT))
        while True:
            try:
                data, (ip, _port) = udp_socket.recvfrom(1024)
            except socket.timeout:
                return replies
            replies.setdefault(ip, json.loads(data))


def save_new_lights(db, replies):
    """Add lights and rooms not seen before. Known lights are left alone, keeping their names."""
    known_ips = {ip for (ip,) in db.query(WizDeviceDB.ip)}
    known_rooms = {room_id for (room_id,) in db.query(RoomDB.room_id)}
    for ip, reply in replies.items():
        room_id = reply.get("result", {}).get("roomId")
        if ip not in known_ips:
            db.add(WizDeviceDB(ip=ip, alias=default_alias(ip), info=reply, room_id=room_id, is_new=True))
        if room_id and room_id not in known_rooms:
            db.add(RoomDB(room_id=room_id, name=f"Room {room_id}"))
            known_rooms.add(room_id)  # two new lights may share a new room
    db.commit()
