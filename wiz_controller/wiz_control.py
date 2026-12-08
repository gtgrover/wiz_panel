"""Talk to WiZ lights: small JSON messages over UDP.

WiZ calls a light's live settings its "pilot": state (on/off), color (r, g, b),
dimming (brightness in percent) and temp (white temperature in kelvin).
"""
import json
import socket

WIZ_PORT = 38899


def send_command(ip, command):
    message = json.dumps(command).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(message, (ip, WIZ_PORT))


def get_device_status(ip, timeout=2):
    """Return the light's raw getPilot reply, or None if it didn't answer in time."""
    message = json.dumps({"method": "getPilot", "params": {}}).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(message, (ip, WIZ_PORT))
            data, _ = sock.recvfrom(1024)
            return json.loads(data)
        except Exception:
            return None


def get_pilot(ip):
    """Return the light's pilot settings, or {} if it is unreachable."""
    status = get_device_status(ip)
    return status.get("result", {}) if status else {}


def set_state(ip, on):
    send_command(ip, {"method": "setState", "params": {"state": on}})


def set_pilot(ip, **settings):
    send_command(ip, {"method": "setPilot", "params": settings})


def rgb_from_hex(color):
    """'#ff8000' -> {'r': 255, 'g': 128, 'b': 0}, ready to pass to set_pilot."""
    return dict(zip("rgb", bytes.fromhex(color.lstrip("#"))))


def hex_from_pilot(pilot):
    return "#{:02x}{:02x}{:02x}".format(pilot.get("r", 0), pilot.get("g", 0), pilot.get("b", 0))
