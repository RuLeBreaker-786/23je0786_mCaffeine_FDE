import os
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / ".scratch" / "pytest"
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)

# Must be set before the app is imported.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{TMP / 'test.db'}"
os.environ["LOCAL_STORAGE_DIR"] = str(TMP / "files")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["DEMO_PASSWORD"] = "test-pass-123"
os.environ["SECRET_KEY"] = "test-secret"
os.environ.setdefault("OCR_ENABLED", "true")

FIXTURES = ROOT / "tests" / "fixtures"
PASSWORD = "test-pass-123"


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app.db import Base, engine, init_db
    from app.main import app

    Base.metadata.drop_all(engine)
    init_db()
    from scripts.seed import seed_users

    seed_users(PASSWORD)
    with TestClient(app) as c:
        yield c


def token(client, username: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.cookies.clear()  # use explicit Bearer headers so users never mix
    return {"Authorization": f"Bearer {r.json()['token']}"}


def pdf(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()
