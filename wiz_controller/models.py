# Pydantic models and group tracking
from pydantic import BaseModel
from typing import Dict, List

class WizDevice(BaseModel):
    ip: str
    alias: str = None

class DeviceGroup(BaseModel):
    name: str
    device_ips: List[str]

devices: Dict[str, WizDevice] = {}
groups: Dict[str, DeviceGroup] = {}
