import os
import tempfile

os.environ["RCT_DATABASE_URL"] = "sqlite:///./test_portal.db"
os.environ["RCT_SECRET_KEY"] = "test-secret"
os.environ["RCT_ADMIN_EMAIL"] = "admin@example.com"
os.environ["RCT_ADMIN_PASSWORD"] = "admin-secret-1"

import pytest
from fastapi.testclient import TestClient

from rct_portal.main import create_app


@pytest.fixture(scope="module")
def client():
    app = create_app(disable_collector=True)
    with TestClient(app) as c:
        yield c


def test_login_page(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert "Anmelden" in r.text


def test_admin_seeded_and_login(client):
    r = client.post(
        "/login",
        data={"email": "admin@example.com", "password": "admin-secret-1"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = client.get("/")
    assert r.status_code == 200
    assert "Verwaltung" in r.text


def test_admin_creates_demo_system_and_customer_redeems(client):
    r = client.post(
        "/admin/systems",
        data={
            "name": "Testanlage",
            "serial": "RCT-TEST-0001",
            "location": "Testdorf",
            "pv_kwp": "8.4",
            "battery_kwh": "5",
            "mode": "demo",
            "inverter_host": "",
            "inverter_port": "8899",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    from rct_portal.database import SessionLocal
    from rct_portal.models import System

    db = SessionLocal()
    try:
        system = db.query(System).filter(System.serial == "RCT-TEST-0001").first()
        assert system is not None
        assert system.invite_code
        code = system.invite_code
        system_id = system.id
    finally:
        db.close()

    client.get("/logout")
    r = client.post(
        "/register",
        data={
            "email": "kunde@example.com",
            "name": "Kunde",
            "password": "kundenpasswort",
            "password2": "kundenpasswort",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = client.get("/")
    assert "keine PV-Anlage verknüpft" in r.text

    r = client.post("/redeem", data={"code": code.lower()}, follow_redirects=False)
    assert r.status_code == 303

    r = client.get(f"/?system={system_id}")
    assert "Testanlage" in r.text

    r = client.get(f"/api/systems/{system_id}/live")
    assert r.status_code == 200
    assert "data" in r.json()


def test_unauthorized_system_access_blocked(client):
    from rct_portal.database import SessionLocal
    from rct_portal.models import System, User, hash_password

    db = SessionLocal()
    try:
        other = User(email="fremd@example.com", name="Fremd", password_hash=hash_password("fremdpasswort1"))
        db.add(other)
        db.commit()
        other_id = other.id
        system_id = db.query(System).filter(System.serial == "RCT-TEST-0001").first().id
    finally:
        db.close()

    client.get("/logout")
    client.post("/login", data={"email": "fremd@example.com", "password": "fremdpasswort1"})
    r = client.get(f"/api/systems/{system_id}/live")
    assert r.status_code == 404
    client.get("/logout")


def test_demo_collector_produces_measurements(client):
    from rct_portal.collector import collect_all
    from rct_portal.database import SessionLocal
    from rct_portal.models import Measurement, System

    collect_all(30)
    db = SessionLocal()
    try:
        db.expire_all()
        system = db.query(System).filter(System.serial == "RCT-TEST-0001").first()
        rows = db.query(Measurement).filter(Measurement.system_id == system.id).all()
        assert len(rows) == 1
        m = rows[0]
        assert m.pv_power >= 0
        assert 0 <= m.battery_soc <= 100
        assert m.load_power > 0
        assert system.is_online
    finally:
        db.close()
