import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload

from ..database import get_db, utcnow
from ..models import Measurement, System, User
from .auth import current_user, require_user
from ..templates import templates

router = APIRouter()


def user_systems(db: Session, user: User) -> list[System]:
    if user.is_admin:
        return db.query(System).order_by(System.name).all()
    return (
        db.query(System)
        .join(System.users)
        .filter(User.id == user.id)
        .order_by(System.name)
        .all()
    )


def accessible_system(db: Session, user: User, system_id: int) -> System | None:
    system = (
        db.query(System)
        .options(joinedload(System.users))
        .filter(System.id == system_id)
        .first()
    )
    if system is None:
        return None
    if user.is_admin or any(u.id == user.id for u in system.users):
        return system
    return None


def latest_measurement(db: Session, system_id: int) -> Measurement | None:
    return (
        db.query(Measurement)
        .filter(Measurement.system_id == system_id)
        .order_by(Measurement.ts.desc())
        .first()
    )


def day_totals(db: Session, system_id: int, day_start: datetime, day_end: datetime) -> dict:
    rows = (
        db.query(Measurement)
        .filter(
            Measurement.system_id == system_id,
            Measurement.ts >= day_start,
            Measurement.ts < day_end,
        )
        .order_by(Measurement.ts)
        .all()
    )
    totals = {"pv_kwh": 0.0, "feed_kwh": 0.0, "grid_kwh": 0.0, "load_kwh": 0.0}
    counters = {
        "pv_kwh": "pv_yield_total",
        "feed_kwh": "grid_feed_total",
        "grid_kwh": "grid_load_total",
        "load_kwh": "load_total",
    }
    for key, column in counters.items():
        series = [getattr(m, column) for m in rows if getattr(m, column) is not None]
        if len(series) >= 2 and series[-1] > series[0]:
            totals[key] = round(series[-1] - series[0], 2)
    return totals


def local_day_bounds(now_local: datetime) -> tuple[datetime, datetime]:
    day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    return day_start, day_start + timedelta(days=1)


def to_local(utc_dt: datetime, tz):
    return utc_dt.replace(tzinfo=timezone.utc).astimezone(tz)


@router.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    systems = user_systems(db, user)
    if not systems:
        return templates.TemplateResponse(request, "no_system.html", {"user": user})

    system_id = request.query_params.get("system")
    system = None
    if system_id and system_id.isdigit():
        system = accessible_system(db, user, int(system_id))
    if system is None:
        system = systems[0]

    tz = request.app.state.tz
    now_local = to_local(utcnow(), tz)
    day_start, day_end = local_day_bounds(now_local)
    day_start_utc = day_start.astimezone(timezone.utc).replace(tzinfo=None)

    latest = latest_measurement(db, system.id)
    totals = day_totals(db, system.id, day_start_utc, day_start_utc + timedelta(days=1))

    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user,
        "systems": systems,
        "system": system,
        "latest": latest,
        "totals": totals,
        "now": now_local,
        "local_ts": latest.ts.replace(tzinfo=timezone.utc).astimezone(tz).isoformat() if latest else None,
    })


@router.get("/history/{system_id}", response_class=HTMLResponse)
def history(system_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    system = accessible_system(db, user, system_id)
    if system is None:
        raise HTTPException(status_code=404, detail="Anlage nicht gefunden")
    tz = request.app.state.tz

    day_param = request.query_params.get("day", "")
    now_local = to_local(utcnow(), tz)
    try:
        day = datetime.strptime(day_param, "%Y-%m-%d")
    except ValueError:
        day = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    day = min(day, now_local.replace(hour=0, minute=0, second=0, microsecond=0))
    prev_day = day - timedelta(days=1)
    next_day = day + timedelta(days=1) if day < now_local.replace(hour=0, minute=0, second=0, microsecond=0) else None

    day_start_utc = day.replace(tzinfo=timezone.utc).astimezone(timezone.utc).replace(tzinfo=None)
    rows = (
        db.query(Measurement)
        .filter(
            Measurement.system_id == system.id,
            Measurement.ts >= day_start_utc,
            Measurement.ts < day_start_utc + timedelta(days=1),
        )
        .order_by(Measurement.ts)
        .all()
    )

    buckets: dict[datetime, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for m in rows:
        local_ts = to_local(m.ts, tz)
        bucket = local_ts.replace(minute=(local_ts.minute // 15) * 15, second=0, microsecond=0)
        for field in ("pv_power", "grid_power", "battery_power", "load_power", "battery_soc"):
            value = getattr(m, field)
            if value is not None:
                buckets[bucket][field].append(value)

    points = []
    for bucket in sorted(buckets):
        fields = buckets[bucket]
        points.append({
            "t": bucket.strftime("%H:%M"),
            "pv": round(statistics.mean(fields["pv_power"]), 1) if fields["pv_power"] else 0.0,
            "grid": round(statistics.mean(fields["grid_power"]), 1) if fields["grid_power"] else 0.0,
            "battery": round(statistics.mean(fields["battery_power"]), 1) if fields["battery_power"] else 0.0,
            "load": round(statistics.mean(fields["load_power"]), 1) if fields["load_power"] else 0.0,
            "soc": round(statistics.mean(fields["battery_soc"]), 1) if fields["battery_soc"] else None,
        })

    day_start_local = day
    day_end_utc = (day_start_local + timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
    totals = day_totals(db, system.id, day_start_utc, day_end_utc)

    return templates.TemplateResponse(request, "history.html", {
        "user": user,
        "systems": user_systems(db, user),
        "system": system,
        "day": day.strftime("%Y-%m-%d"),
        "prev_day": prev_day.strftime("%Y-%m-%d"),
        "next_day": next_day.strftime("%Y-%m-%d") if next_day else None,
        "points": points,
        "totals": totals,
        "is_today": day.date() == now_local.date(),
    })


@router.get("/redeem", response_class=HTMLResponse)
def redeem_form(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "redeem.html", {"user": user, "error": None})


@router.post("/redeem")
def redeem(request: Request, code: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    system = db.query(System).filter(System.invite_code == code.strip().upper()).first()
    if system is None:
        return templates.TemplateResponse(request, "redeem.html", {
            "user": user, "error": "Kein passender Anlagen-Code gefunden."
        }, status_code=404)
    if user in system.users:
        return RedirectResponse(f"/?system={system.id}", status_code=303)
    system.users.append(user)
    db.commit()
    return RedirectResponse(f"/?system={system.id}", status_code=303)


@router.get("/api/systems")
def api_systems(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    systems = user_systems(db, user)
    return [
        {
            "id": s.id,
            "name": s.name,
            "serial": s.serial,
            "online": s.is_online,
            "last_poll": s.last_poll.isoformat() + "Z" if s.last_poll else None,
        }
        for s in systems
    ]


@router.get("/api/systems/{system_id}/live")
def api_live(system_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    system = accessible_system(db, user, system_id)
    if system is None:
        raise HTTPException(status_code=404, detail="Anlage nicht gefunden")
    latest = latest_measurement(db, system.id)
    if latest is None:
        return {"online": system.is_online, "data": None}
    return {
        "online": system.is_online,
        "last_poll": system.last_poll.isoformat() + "Z" if system.last_poll else None,
        "data": {
            "pv_power": latest.pv_power,
            "grid_power": latest.grid_power,
            "battery_power": latest.battery_power,
            "battery_soc": latest.battery_soc,
            "load_power": latest.load_power,
            "ts": latest.ts.isoformat() + "Z",
        },
    }


@router.get("/api/systems/{system_id}/history")
def api_history(system_id: int, request: Request, day: str = "", db: Session = Depends(get_db)):
    user = require_user(request, db)
    system = accessible_system(db, user, system_id)
    if system is None:
        raise HTTPException(status_code=404, detail="Anlage nicht gefunden")
    tz = request.app.state.tz
    try:
        day_dt = datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        day_dt = to_local(utcnow(), tz).replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_utc = day_dt.replace(tzinfo=timezone.utc).astimezone(timezone.utc).replace(tzinfo=None)
    rows = (
        db.query(Measurement)
        .filter(
            Measurement.system_id == system.id,
            Measurement.ts >= day_start_utc,
            Measurement.ts < day_start_utc + timedelta(days=1),
        )
        .order_by(Measurement.ts)
        .all()
    )
    return [
        {
            "ts": m.ts.isoformat() + "Z",
            "pv_power": m.pv_power,
            "grid_power": m.grid_power,
            "battery_power": m.battery_power,
            "battery_soc": m.battery_soc,
            "load_power": m.load_power,
        }
        for m in rows
    ]
