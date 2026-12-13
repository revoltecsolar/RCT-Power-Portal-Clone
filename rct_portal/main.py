import threading
import time
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .database import SessionLocal, engine, utcnow
from .models import Base, System, User, hash_password
from .routers import admin, auth, dashboard
from .collector import collect_all


def seed() -> None:
    db = SessionLocal()
    try:
        Base.metadata.create_all(bind=engine)
        admin = db.query(User).filter(User.email == settings.admin_email).first()
        if admin is None:
            db.add(
                User(
                    email=settings.admin_email,
                    name="Administrator",
                    password_hash=hash_password(settings.admin_password),
                    is_admin=True,
                )
            )
            db.commit()
        if settings.create_demo_system and db.query(System).count() == 0:
            from datetime import timezone

            system = System(
                name="Demo-Anlage Musterstadt",
                serial="RCT-DEMO-0001",
                location="Musterstadt",
                pv_kwp=9.8,
                battery_kwh=10.0,
                mode="demo",
                invite_code="DEMO0001",
                created_at=utcnow(),
            )
            admin = db.query(User).filter(User.email == settings.admin_email).first()
            system.users.append(admin)
            db.add(system)
            db.commit()
    finally:
        db.close()


def collector_loop() -> None:
    while True:
        try:
            collect_all(settings.collector_interval)
        except Exception:
            traceback.print_exc()
        time.sleep(settings.collector_interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed()
    disable_collector = getattr(app.state, "disable_collector", False)
    if disable_collector:
        yield
        return
    thread = threading.Thread(target=collector_loop, daemon=True, name="rct-collector")
    thread.start()
    yield


def create_app(disable_collector: bool = False) -> FastAPI:
    app = FastAPI(title="RCT Power Portal Clone", lifespan=lifespan)
    app.state.settings = settings
    app.state.tz = ZoneInfo(settings.timezone)
    app.state.disable_collector = disable_collector
    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, max_age=settings.session_max_age)

    app.mount("/static", StaticFiles(directory="rct_portal/static"), name="static")
    app.include_router(auth.router)
    app.include_router(dashboard.router)
    app.include_router(admin.router)
    return app


app = create_app()
