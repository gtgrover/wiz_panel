# Control logic
import socket
import json

def send_command(ip, command):
    message = json.dumps(command).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(message, (ip, 38899))

def get_device_status(ip, timeout=2):
    import socket
    import json
    message = json.dumps({"method": "getPilot", "params": {}}).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(message, (ip, 38899))
            data, _ = sock.recvfrom(1024)
            return json.loads(data)
        except Exception:
            return None
