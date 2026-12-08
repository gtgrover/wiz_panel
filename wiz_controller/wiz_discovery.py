"""Find WiZ lights by broadcasting on the local network, and save new ones."""
import socket
import json
from database import SessionLocal, WizDeviceDB, RoomDB
from wiz_control import WIZ_PORT


def default_alias(ip):
    """The name a light gets when discovered; the UI treats it as "not named yet"."""
    return f"Wiz-{ip}"


def discover_wiz_devices(timeout=2):
    devices = []
    message = json.dumps({"method": "getSystemConfig", "params": {}}).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket, SessionLocal() as db:
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp_socket.settimeout(timeout)
        udp_socket.sendto(message, ('255.255.255.255', WIZ_PORT))
        while True:
            try:
                data, addr = udp_socket.recvfrom(1024)
                ip = addr[0]
                info = json.loads(data)
                room_id = info.get('result', {}).get('roomId')
                if ip not in [d['ip'] for d in devices]:
                    devices.append({"ip": ip, "data": info})
                    # Save to DB if not exists
                    if not db.query(WizDeviceDB).filter_by(ip=ip).first():
                        db_dev = WizDeviceDB(ip=ip, alias=default_alias(ip), info=info, room_id=room_id, is_new=True)
                        db.add(db_dev)
                        db.commit()
                    # Create room entry if room_id exists and not in DB
                    if room_id and not db.query(RoomDB).filter_by(room_id=room_id).first():
                        db.add(RoomDB(room_id=room_id, name=f"Room {room_id}"))
                        db.commit()
            except socket.timeout:
                break
    return devices
