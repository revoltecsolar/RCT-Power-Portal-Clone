import os

from sqlalchemy.engine import URL


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self) -> None:
        self.database_url = os.environ.get(
            "RCT_DATABASE_URL", "sqlite:///./data/portal.db"
        )
        self.secret_key = os.environ.get("RCT_SECRET_KEY", "dev-secret-change-me")
        self.session_max_age = int(os.environ.get("RCT_SESSION_MAX_AGE", "86400"))
        self.collector_interval = float(os.environ.get("RCT_COLLECTOR_INTERVAL", "30"))
        self.inverter_timeout = float(os.environ.get("RCT_INVERTER_TIMEOUT", "5"))
        self.admin_email = os.environ.get("RCT_ADMIN_EMAIL", "admin@example.com")
        self.admin_password = os.environ.get("RCT_ADMIN_PASSWORD", "admin1234")
        self.registration_enabled = _bool("RCT_REGISTRATION_ENABLED", True)
        self.timezone = os.environ.get("RCT_TIMEZONE", "Europe/Berlin")
        self.create_demo_system = _bool("RCT_CREATE_DEMO_SYSTEM", False)


settings = Settings()


def sqlalchemy_url(raw: str) -> str:
    if raw.startswith("sqlite:///./"):
        path = raw[len("sqlite:///./"):]
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
    return raw
