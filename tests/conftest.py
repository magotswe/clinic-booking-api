from __future__ import annotations

from datetime import datetime, timedelta, time, date
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Doctor, Patient, WorkingHours


# Use an in-memory SQLite DB shared across connections for tests.
SQLALCHEMY_DATABASE_URL = "sqlite://"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        # Seed one doctor (Mon-Fri 09:00-17:00) and one patient
        doctor = Doctor(id=1, name="Dr. Test", specialty="General")
        patient = Patient(id=1, name="Patient One", email="p1@example.com")
        patient2 = Patient(id=2, name="Patient Two", email="p2@example.com")
        db.add_all([doctor, patient, patient2])
        db.flush()
        for dow in range(0, 5):
            db.add(WorkingHours(doctor_id=1, day_of_week=dow, start_time=time(9, 0), end_time=time(17, 0)))
        db.commit()
    finally:
        db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def client():
    return TestClient(app)


def next_weekday(days_ahead: int = 1) -> date:
    """Return a date that is a weekday (Mon-Fri) at least days_ahead from now."""
    d = datetime.now().date() + timedelta(days=days_ahead)
    while d.weekday() > 4:  # skip Sat/Sun
        d += timedelta(days=1)
    return d


def dt_on(day: date, hour: int, minute: int = 0) -> str:
    return datetime.combine(day, time(hour, minute)).isoformat()
