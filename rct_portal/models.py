import hashlib
import hmac
import secrets

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Table, Text
from sqlalchemy.orm import DeclarativeBase, relationship

from .config import settings


class Base(DeclarativeBase):
    pass


user_system = Table(
    "user_system",
    Base.metadata,
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    Column("system_id", ForeignKey("systems.id"), primary_key=True),
)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return hmac.compare_digest(candidate, digest)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, default="")
    password_hash = Column(String(255), nullable=False)
    is_admin = Column(Boolean, nullable=False, default=False)
    systems = relationship("System", secondary=user_system, back_populates="users")


class System(Base):
    __tablename__ = "systems"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    serial = Column(String(64), unique=True, nullable=False, index=True)
    location = Column(String(120), nullable=False, default="")
    pv_kwp = Column(Float, nullable=False, default=10.0)
    battery_kwh = Column(Float, nullable=False, default=0.0)
    mode = Column(String(16), nullable=False, default="inverter")
    inverter_host = Column(String(255), nullable=False, default="")
    inverter_port = Column(Integer, nullable=False, default=8899)
    invite_code = Column(String(12), unique=True, nullable=False, index=True)
    is_online = Column(Boolean, nullable=False, default=False)
    last_poll = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False)
    users = relationship("User", secondary=user_system, back_populates="systems")
    measurements = relationship(
        "Measurement", back_populates="system", cascade="all, delete-orphan"
    )


class Measurement(Base):
    __tablename__ = "measurements"

    id = Column(Integer, primary_key=True)
    system_id = Column(Integer, ForeignKey("systems.id"), nullable=False, index=True)
    ts = Column(DateTime, nullable=False, index=True)

    pv_power = Column(Float, nullable=True)
    grid_power = Column(Float, nullable=True)
    battery_power = Column(Float, nullable=True)
    battery_soc = Column(Float, nullable=True)
    load_power = Column(Float, nullable=True)

    pv_yield_total = Column(Float, nullable=True)
    load_total = Column(Float, nullable=True)
    grid_feed_total = Column(Float, nullable=True)
    grid_load_total = Column(Float, nullable=True)

    system = relationship("System", back_populates="measurements")
