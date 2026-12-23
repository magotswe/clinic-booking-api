from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .database import Base, engine, SessionLocal
from .models import Doctor, WorkingHours, Patient
from .routers import appointments as appointments_router


def seed_data() -> None:
    """Seed 5 doctors with working hours and a sample patient if DB is empty."""
    db = SessionLocal()
    try:
        if db.query(Doctor).count() > 0:
            return

        doctors = [
            Doctor(name="Dr. Alice Smith", specialty="General Practice"),
            Doctor(name="Dr. Brian Lee", specialty="Pediatrics"),
            Doctor(name="Dr. Carol Nguyen", specialty="Dermatology"),
            Doctor(name="Dr. David Patel", specialty="Cardiology"),
            Doctor(name="Dr. Emma Johnson", specialty="Family Medicine"),
        ]
        db.add_all(doctors)
        db.flush()  # assign IDs

        # Working hours: Mon-Fri 09:00-17:00 for most; vary a bit for realism.
        schedules = {
            doctors[0].id: [(d, time(9, 0), time(17, 0)) for d in range(0, 5)],  # Mon-Fri
            doctors[1].id: [(d, time(8, 30), time(16, 30)) for d in range(0, 5)],
            doctors[2].id: [(d, time(10, 0), time(18, 0)) for d in range(0, 4)]  # Mon-Thu
                           + [(5, time(9, 0), time(13, 0))],  # Sat half day
            doctors[3].id: [(d, time(9, 0), time(15, 0)) for d in range(0, 5)],
            doctors[4].id: [(d, time(11, 0), time(19, 0)) for d in range(1, 6)],  # Tue-Sat
        }

        for doctor_id, slots in schedules.items():
            for day_of_week, start, end in slots:
                db.add(
                    WorkingHours(
                        doctor_id=doctor_id,
                        day_of_week=day_of_week,
                        start_time=start,
                        end_time=end,
                    )
                )

        # Sample patients for convenience
        patients = [
            Patient(name="John Doe", email="john.doe@example.com"),
            Patient(name="Jane Roe", email="jane.roe@example.com"),
            Patient(name="Test Patient", email="test.patient@example.com"),
        ]
        db.add_all(patients)

        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_data()
    yield


app = FastAPI(
    title="Clinic Booking API",
    version="1.0.0",
    description="A simple clinic appointment booking system for a small clinic.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(appointments_router.router)

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")
