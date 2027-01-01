from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Doctor, Appointment, AppointmentStatus, Patient
from ..schemas import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentCancel,
    AppointmentReschedule,
    AvailabilityResponse,
    DoctorOut,
    PatientOut,
    PatientCreate,
)
from .. import services
from ..email_utils import send_email, send_welcome_email

router = APIRouter()


def _doctor_label(db: Session, doctor_id: int) -> str:
    doctor = db.get(Doctor, doctor_id)
    return f"{doctor.name} ({doctor.specialty})" if doctor else f"Doctor #{doctor_id}"


def _queue_patient_email(
    background_tasks: BackgroundTasks, db: Session, patient_id: int, subject: str, body: str
) -> None:
    patient = db.get(Patient, patient_id)
    if patient:
        background_tasks.add_task(send_email, patient.email, subject, body)


@router.get("/doctors", response_model=list[DoctorOut])
def list_doctors(db: Session = Depends(get_db)):
    return list(db.scalars(select(Doctor).order_by(Doctor.id)).all())


@router.get("/patients", response_model=list[PatientOut])
def list_patients(db: Session = Depends(get_db)):
    return list(db.scalars(select(Patient).order_by(Patient.id)).all())


@router.post("/patients", response_model=PatientOut, status_code=status.HTTP_201_CREATED)
def create_patient(payload: PatientCreate, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    existing = db.scalars(select(Patient).where(Patient.email == payload.email)).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A patient with this email already exists.")
    patient = Patient(name=payload.name.strip(), email=payload.email.strip().lower())
    db.add(patient)
    db.commit()
    db.refresh(patient)
    background_tasks.add_task(send_welcome_email, patient.email, patient.name)
    return patient


@router.get("/doctors/{doctor_id}/availability", response_model=AvailabilityResponse)
def get_availability(
    doctor_id: int,
    date: date = Query(..., description="Date to check availability for (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
):
    slots = services.get_available_slots(db, doctor_id, date)
    return AvailabilityResponse(doctor_id=doctor_id, date=date, available_slots=slots)


@router.post("/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(
    payload: AppointmentCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    appt = services.book_appointment(
        db,
        doctor_id=payload.doctor_id,
        patient_id=payload.patient_id,
        start=payload.start_time,
    )
    _queue_patient_email(
        background_tasks,
        db,
        appt.patient_id,
        "Appointment confirmed",
        f"Your appointment with {_doctor_label(db, appt.doctor_id)} is confirmed for "
        f"{appt.start_time.strftime('%A, %d %B %Y at %H:%M')}.\n\n"
        "You can view, reschedule, or cancel it in Clinic Booking.\n\n"
        "Thank you,\nClinic Booking Team",
    )
    return appt


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
def get_appointment(appointment_id: int, db: Session = Depends(get_db)):
    return services.get_appointment_or_404(db, appointment_id)


@router.patch("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment(
    appointment_id: int,
    payload: AppointmentCancel,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    appt = services.cancel_appointment(db, appointment_id, payload.reason)
    _queue_patient_email(
        background_tasks,
        db,
        appt.patient_id,
        "Appointment cancelled",
        f"Your appointment with {_doctor_label(db, appt.doctor_id)} on "
        f"{appt.start_time.strftime('%A, %d %B %Y at %H:%M')} has been cancelled.\n"
        f"Reason: {appt.cancellation_reason}\n\n"
        "The slot is now available for another patient.\n\n"
        "Thank you,\nClinic Booking Team",
    )
    return appt


@router.patch("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule_appointment(
    appointment_id: int,
    payload: AppointmentReschedule,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    appt = services.reschedule_appointment(db, appointment_id, payload.start_time)
    _queue_patient_email(
        background_tasks,
        db,
        appt.patient_id,
        "Appointment rescheduled",
        f"Your appointment with {_doctor_label(db, appt.doctor_id)} has been moved to "
        f"{appt.start_time.strftime('%A, %d %B %Y at %H:%M')}.\n\n"
        "You can view or cancel it in Clinic Booking.\n\n"
        "Thank you,\nClinic Booking Team",
    )
    return appt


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
