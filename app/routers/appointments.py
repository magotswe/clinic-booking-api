from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Doctor, Appointment, AppointmentStatus
from ..schemas import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentCancel,
    AppointmentReschedule,
    AvailabilityResponse,
    DoctorOut,
)
from .. import services

router = APIRouter()


@router.get("/doctors", response_model=list[DoctorOut])
def list_doctors(db: Session = Depends(get_db)):
    return list(db.scalars(select(Doctor).order_by(Doctor.id)).all())


@router.get("/doctors/{doctor_id}/availability", response_model=AvailabilityResponse)
def get_availability(
    doctor_id: int,
    date: date = Query(..., description="Date to check availability for (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
):
    slots = services.get_available_slots(db, doctor_id, date)
    return AvailabilityResponse(doctor_id=doctor_id, date=date, available_slots=slots)


@router.post("/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(payload: AppointmentCreate, db: Session = Depends(get_db)):
    appt = services.book_appointment(
        db,
        doctor_id=payload.doctor_id,
        patient_id=payload.patient_id,
        start=payload.start_time,
    )
    return appt


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
def get_appointment(appointment_id: int, db: Session = Depends(get_db)):
    return services.get_appointment_or_404(db, appointment_id)


@router.patch("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment(
    appointment_id: int, payload: AppointmentCancel, db: Session = Depends(get_db)
):
    return services.cancel_appointment(db, appointment_id, payload.reason)


@router.patch("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule_appointment(
    appointment_id: int, payload: AppointmentReschedule, db: Session = Depends(get_db)
):
    return services.reschedule_appointment(db, appointment_id, payload.start_time)


@router.get("/patients/{patient_id}/appointments", response_model=list[AppointmentOut])
def list_patient_appointments(
    patient_id: int,
    upcoming_only: bool = Query(True, description="If true, return only future booked appointments"),
    db: Session = Depends(get_db),
):
    services.ensure_patient_exists(db, patient_id)

    stmt = select(Appointment).where(Appointment.patient_id == patient_id)
    if upcoming_only:
        stmt = stmt.where(
            Appointment.status == AppointmentStatus.BOOKED,
            Appointment.start_time >= services.now_naive(),
        )
    stmt = stmt.order_by(Appointment.start_time.asc())
    return list(db.scalars(stmt).all())
