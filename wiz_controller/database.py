"""SQLite tables. The file lives at $WIZ_DB_PATH, or wiz_devices.db in the repository root."""
import os
from sqlalchemy import create_engine, Column, String, Integer, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("WIZ_DB_PATH", os.path.join(BASE_DIR, "wiz_devices.db"))
DATABASE_URL = f"sqlite:///{DB_PATH}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class WizDeviceDB(Base):
    __tablename__ = "wiz_devices"
    id = Column(Integer, primary_key=True, index=True)
    ip = Column(String, unique=True, index=True)
    alias = Column(String, index=True)
    state = Column(Boolean, default=False)
    info = Column(JSON, default={})
    room_id = Column(String, index=True)
    is_new = Column(Boolean, default=True)  # discovered but not yet renamed; shows a "New" badge

class RoomDB(Base):
    __tablename__ = "rooms"
    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, unique=True, index=True)  # the room id the lights report, not our own id
    name = Column(String, index=True)

class RoomPresetDB(Base):
    __tablename__ = "room_presets"
    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, index=True)
    name = Column(String, index=True)
    settings = Column(JSON)  # one entry per light, as built by rooms.snapshot_room

class TimerDB(Base):
    """A saved timer. It does nothing until lights are assigned to it (see TimerTargetDB)."""
    __tablename__ = "timers"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    action = Column(String)  # "on", "off" or "preset"
    preset_id = Column(Integer, nullable=True)  # only for action "preset"; the preset knows its own lights
    fire_at = Column(DateTime)  # the next firing, in local time
    repeat_daily = Column(Boolean, default=False)
    enabled = Column(Boolean, default=True)
    targets = relationship("TimerTargetDB", cascade="all, delete-orphan", lazy="selectin")

class TimerTargetDB(Base):
    """One thing a timer switches: a device (by IP), a room (by WiZ room id) or the whole house."""
    __tablename__ = "timer_targets"
    id = Column(Integer, primary_key=True)
    timer_id = Column(Integer, ForeignKey("timers.id"), index=True)
    kind = Column(String)  # "device", "room" or "house"
    ref = Column(String, nullable=True)  # the IP or room id; empty for "house"


def create_tables():
    """Create any missing tables. Existing tables and their data are left as they are."""
    Base.metadata.create_all(bind=engine)
