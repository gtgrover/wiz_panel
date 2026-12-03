# Database setup for Wiz devices
import os
from sqlalchemy import create_engine, Column, String, Integer, Boolean, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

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
    is_new = Column(Boolean, default=True)  # New field to track if device is new

class RoomDB(Base):
    __tablename__ = "rooms"
    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, unique=True, index=True)
    name = Column(String, index=True)

class RoomPresetDB(Base):
    __tablename__ = "room_presets"
    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String, index=True)
    name = Column(String, index=True)
    settings = Column(JSON)  # Stores a list of device settings for the room

Base.metadata.create_all(bind=engine)
