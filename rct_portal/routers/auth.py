from datetime import timedelta, datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..database import get_db, utcnow
from ..models import User, verify_password, hash_password
from ..templates import templates

router = APIRouter()


def current_user(request: Request, db: Session) -> User | None:
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    return db.get(User, user_id)


def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def require_admin(request: Request, db: Session) -> User:
    user = require_user(request, db)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administratorrechte erforderlich")
    return user


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(
        request, "login.html", {"error": None, "email": ""}
    )


@router.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == email.strip().lower()).first()
    if user is None or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request, "login.html", {"error": "E-Mail oder Passwort ist falsch.", "email": email},
            status_code=401,
        )
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)


@router.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    if not request.app.state.settings.registration_enabled:
        return templates.TemplateResponse(request, "message.html", {
            "title": "Registrierung deaktiviert",
            "message": "Die Selbstregistrierung ist derzeit deaktiviert. Bitte wenden Sie sich an Ihren Installer.",
        }, status_code=403)
    return templates.TemplateResponse(request, "register.html", {"error": None})


@router.post("/register")
def register(
    request: Request,
    email: str = Form(...),
    name: str = Form(""),
    password: str = Form(...),
    password2: str = Form(...),
    db: Session = Depends(get_db),
):
    if not request.app.state.settings.registration_enabled:
        raise HTTPException(status_code=403, detail="Registrierung deaktiviert")
    email = email.strip().lower()
    error = None
    if "@" not in email or len(email) < 5:
        error = "Bitte eine gültige E-Mail-Adresse angeben."
    elif len(password) < 8:
        error = "Das Passwort muss mindestens 8 Zeichen lang sein."
    elif password != password2:
        error = "Die Passwörter stimmen nicht überein."
    elif db.query(User).filter(User.email == email).first() is not None:
        error = "Für diese E-Mail-Adresse existiert bereits ein Konto."
    if error:
        return templates.TemplateResponse(request, "register.html", {"error": error}, status_code=400)
    user = User(email=email, name=name.strip(), password_hash=hash_password(password), is_admin=False)
    db.add(user)
    db.commit()
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
