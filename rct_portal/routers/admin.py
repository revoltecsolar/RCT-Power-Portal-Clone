import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db, utcnow
from ..models import Measurement, System, User, hash_password
from .dashboard import user_systems
from ..templates import templates

router = APIRouter()


def _unique_code(db: Session) -> str:
    while True:
        code = secrets.token_hex(4).upper()
        if db.query(System).filter(System.invite_code == code).first() is None:
            return code


def _unique_serial(db: Session) -> str:
    while True:
        serial = f"RCT-DEMO-{secrets.token_hex(3).upper()}"
        if db.query(System).filter(System.serial == serial).first() is None:
            return serial


@router.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request, db: Session = Depends(get_db)):
    from ..routers.auth import require_admin

    user = require_admin(request, db)
    systems = (
        db.query(System).order_by(System.name).all()
    )
    users = db.query(User).order_by(User.email).all()
    return templates.TemplateResponse(request, "admin.html", {
        "user": user,
        "systems": systems,
        "users": users,
    })


@router.post("/admin/systems")
def create_system(
    request: Request,
    name: str = Form(...),
    serial: str = Form(""),
    location: str = Form(""),
    pv_kwp: float = Form(10.0),
    battery_kwh: float = Form(0.0),
    mode: str = Form("inverter"),
    inverter_host: str = Form(""),
    inverter_port: int = Form(8899),
    db: Session = Depends(get_db),
):
    from ..routers.auth import require_admin

    user = require_admin(request, db)
    serial = serial.strip() or _unique_serial(db)
    if db.query(System).filter(System.serial == serial).first() is not None:
        raise HTTPException(status_code=400, detail="Seriennummer bereits vorhanden")
    if mode not in ("inverter", "demo"):
        mode = "inverter"
    system = System(
        name=name.strip(),
        serial=serial,
        location=location.strip(),
        pv_kwp=max(0.1, pv_kwp),
        battery_kwh=max(0.0, battery_kwh),
        mode=mode,
        inverter_host=inverter_host.strip(),
        inverter_port=inverter_port,
        invite_code=_unique_code(db),
        created_at=utcnow(),
    )
    system.users.append(user)
    db.add(system)
    db.commit()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/systems/{system_id}/delete")
def delete_system(system_id: int, request: Request, db: Session = Depends(get_db)):
    from ..routers.auth import require_admin

    require_admin(request, db)
    system = db.get(System, system_id)
    if system is not None:
        db.query(Measurement).filter(Measurement.system_id == system.id).delete()
        db.delete(system)
        db.commit()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/systems/{system_id}/grant")
def grant_access(system_id: int, request: Request, user_email: str = Form(...), db: Session = Depends(get_db)):
    from ..routers.auth import require_admin

    require_admin(request, db)
    system = db.get(System, system_id)
    user = db.query(User).filter(User.email == user_email.strip().lower()).first()
    if system is None or user is None:
        raise HTTPException(status_code=404, detail="Anlage oder Benutzer nicht gefunden")
    if user not in system.users:
        system.users.append(user)
        db.commit()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/systems/{system_id}/revoke")
def revoke_access(system_id: int, request: Request, user_id: int = Form(...), db: Session = Depends(get_db)):
    from ..routers.auth import require_admin

    require_admin(request, db)
    system = db.get(System, system_id)
    user = db.get(User, user_id)
    if system is None or user is None:
        raise HTTPException(status_code=404, detail="Anlage oder Benutzer nicht gefunden")
    if user in system.users:
        system.users.remove(user)
        db.commit()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/users")
def create_user(
    request: Request,
    email: str = Form(...),
    name: str = Form(""),
    password: str = Form(...),
    is_admin: str = Form(""),
    db: Session = Depends(get_db),
):
    from ..routers.auth import require_admin

    require_admin(request, db)
    email = email.strip().lower()
    if db.query(User).filter(User.email == email).first() is not None:
        raise HTTPException(status_code=400, detail="E-Mail bereits registriert")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Passwort zu kurz (min. 8 Zeichen)")
    user = User(
        email=email,
        name=name.strip(),
        password_hash=hash_password(password),
        is_admin=bool(is_admin),
    )
    db.add(user)
    db.commit()
    return RedirectResponse("/admin", status_code=303)
