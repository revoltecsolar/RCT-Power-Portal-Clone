import math
import random
from datetime import datetime, timedelta

from .database import SessionLocal, utcnow
from .models import Measurement, System
from .rct_client import RctInverterClient, RctInverterError, to_measurement


def _demo_values(system: System, now: datetime) -> dict:
    hour = now.hour + now.minute / 60.0
    day_of_year = now.timetuple().tm_yday

    seasonal = 0.55 + 0.45 * math.sin((day_of_year - 81) / 365 * 2 * math.pi)
    solar = max(0.0, math.sin((hour - 6) / 12 * math.pi)) if 6 <= hour <= 18 else 0.0
    solar = solar ** 1.2
    clouds = 0.65 + 0.35 * math.sin(now.timestamp() / 900)
    pv = system.pv_kwp * 1000 * solar * seasonal * clouds
    pv = max(0.0, pv * (0.95 + random.random() * 0.1))

    load_base = 350 + 200 * math.sin(now.timestamp() / 3600)
    if 6 <= hour < 9 or 17 <= hour < 21:
        load_base += 800
    elif 11 <= hour < 14:
        load_base += 400
    load = max(120.0, load_base * (0.9 + random.random() * 0.2))

    surplus = pv - load
    battery_soc = 55.0
    if system.battery_kwh > 0:
        phase = math.sin((hour - 4) / 24 * 2 * math.pi)
        battery_soc = min(100.0, max(5.0, 55.0 + 35.0 * phase))
    battery_power = 0.0
    if surplus > 100 and battery_soc < 98:
        battery_power = min(surplus, system.battery_kwh * 1000 * 0.5)
    elif surplus < -100 and battery_soc > 8:
        battery_power = max(surplus, -system.battery_kwh * 1000 * 0.5)

    grid = surplus - battery_power

    day_factor = solar * seasonal
    pv_yield_total = 8000 * (now.timetuple().tm_yday / 365) * 4 + day_factor * 40
    load_total = 9000 * (now.timetuple().tm_yday / 365) * 3.6
    grid_feed_total = max(0.0, pv_yield_total - load_total) * 0.4
    grid_load_total = load_total * 0.25

    return {
        "pv_power": round(pv, 1),
        "grid_power": round(grid, 1),
        "battery_power": round(battery_power, 1),
        "battery_soc": round(battery_soc, 2),
        "load_power": round(load, 1),
        "pv_yield_total": round(pv_yield_total, 3),
        "load_total": round(load_total, 3),
        "grid_feed_total": round(grid_feed_total, 3),
        "grid_load_total": round(grid_load_total, 3),
    }


def poll_inverter(system: System) -> dict:
    client = RctInverterClient(system.inverter_host, system.inverter_port)
    return client.read_all()


def collect_system(system: System, interval: float) -> None:
    now = utcnow()
    try:
        if system.mode == "demo":
            values = _demo_values(system, now)
        else:
            values = to_measurement(poll_inverter(system))
        is_online, last_error = True, ""
    except (RctInverterError, OSError) as exc:
        is_online, last_error = False, str(exc)
        values = None

    db = SessionLocal()
    try:
        if values is not None:
            db.add(
                Measurement(
                    system_id=system.id,
                    ts=now - timedelta(seconds=interval / 2),
                    **values,
                )
            )
            db.query(Measurement).filter(
                Measurement.system_id == system.id,
                Measurement.ts < now - timedelta(days=400),
            ).delete()
        stored = db.get(System, system.id)
        if stored is not None:
            stored.is_online = is_online
            stored.last_error = last_error
            if is_online:
                stored.last_poll = now
        db.commit()
    finally:
        db.close()


def collect_all(interval: float) -> None:
    db = SessionLocal()
    try:
        systems = [
            (s.id, s.mode, s.inverter_host, s.inverter_port, s.pv_kwp, s.battery_kwh)
            for s in db.query(System).all()
        ]
    finally:
        db.close()
    for sid, mode, host, port, pv_kwp, battery_kwh in systems:
        stub = System(
            id=sid,
            mode=mode,
            inverter_host=host,
            inverter_port=port,
            pv_kwp=pv_kwp,
            battery_kwh=battery_kwh,
        )
        try:
            collect_system(stub, interval)
        except Exception as exc:  # never let one system kill the loop
            db = SessionLocal()
            try:
                stored = db.get(System, sid)
                if stored is not None:
                    stored.is_online = False
                    stored.last_error = str(exc)
                    db.commit()
            finally:
                db.close()
