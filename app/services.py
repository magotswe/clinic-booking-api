from __future__ import annotations

from datetime import datetime, timedelta, date, time
from typing import Iterable

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Doctor, Patient, Appointment, WorkingHours, AppointmentStatus

SLOT_MINUTES = 30
BOOKING_CUTOFF_MINUTES = 60  # bonus: prevent bookings within 1 hour of now


def now_naive() -> datetime:
    """Current clinic-local time as a naive datetime (seconds/micros zeroed)."""
    return datetime.now().replace(second=0, microsecond=0)


def slot_end(start: datetime) -> datetime:
    return start + timedelta(minutes=SLOT_MINUTES)


def ensure_doctor_exists(db: Session, doctor_id: int) -> Doctor:
    doctor = db.get(Doctor, doctor_id)
    if not doctor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found.")
    return doctor


def ensure_patient_exists(db: Session, patient_id: int) -> Patient:
    patient = db.get(Patient, patient_id)
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")
    return patient


def get_appointment_or_404(db: Session, appointment_id: int) -> Appointment:
    appt = db.get(Appointment, appointment_id)
    if not appt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    return appt


def validate_slot_alignment(start: datetime) -> None:
    if start.second != 0 or start.microsecond != 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_time must be on a minute boundary with zero seconds.",
        )
    # 30-minute slots: minute must be 00 or 30
    if start.minute % SLOT_MINUTES != 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_time must align to a 30-minute slot (minutes 00 or 30).",
        )


def validate_not_in_past(start: datetime) -> None:
    if start < now_naive():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot book an appointment in the past.",
        )


def validate_booking_cutoff(start: datetime) -> None:
    cutoff = now_naive() + timedelta(minutes=BOOKING_CUTOFF_MINUTES)
    if start < cutoff:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Appointments must be booked at least {BOOKING_CUTOFF_MINUTES} minutes in advance.",
        )


def get_working_hours_for_day(db: Session, doctor_id: int, day: date) -> list[WorkingHours]:
    dow = day.weekday()  # Monday=0
    stmt = (
        select(WorkingHours)
        .where(
            WorkingHours.doctor_id == doctor_id,
            WorkingHours.day_of_week == dow,
        )
        .order_by(WorkingHours.start_time)
    )
    return list(db.scalars(stmt).all())


def is_within_working_hours(start: datetime, end: datetime, working_hours: list[WorkingHours]) -> bool:
    if not working_hours:
        return False
    st = start.time()
    et = end.time()
    for wh in working_hours:
        # Appointment must be fully inside a working window.
        if st >= wh.start_time and et <= wh.end_time:
            return True
    return False


def validate_within_working_hours(db: Session, doctor: Doctor, start: datetime) -> None:
    end = slot_end(start)
    wh = get_working_hours_for_day(db, doctor.id, start.date())
    if not wh:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Doctor is not working on the requested date.",
        )
    if not is_within_working_hours(start, end, wh):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Requested time is outside the doctor's working hours.",
        )


def find_conflicting_appointment(
    db: Session, doctor_id: int, start: datetime, exclude_appointment_id: int | None = None
) -> Appointment | None:
    """Return an existing booked appointment that conflicts with the requested slot."""
    stmt = select(Appointment).where(
        Appointment.doctor_id == doctor_id,
        Appointment.start_time == start,
        Appointment.status == AppointmentStatus.BOOKED,
    )
    if exclude_appointment_id is not None:
        stmt = stmt.where(Appointment.id != exclude_appointment_id)
    return db.scalars(stmt).first()


def assert_slot_available(
    db: Session, doctor_id: int, start: datetime, exclude_appointment_id: int | None = None
) -> None:
    conflict = find_conflicting_appointment(db, doctor_id, start, exclude_appointment_id)
    if conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This time slot is already booked for the selected doctor.",
        )


def generate_slots_for_working_hours(day: date, working_hours: Iterable[WorkingHours]) -> list[datetime]:
    slots: list[datetime] = []
    for wh in working_hours:
        # Build slots from start_time to end_time in 30-min increments.
        current = datetime.combine(day, wh.start_time)
        end_limit = datetime.combine(day, wh.end_time)
        while current + timedelta(minutes=SLOT_MINUTES) <= end_limit:
            slots.append(current)
            current += timedelta(minutes=SLOT_MINUTES)
    return slots


def get_available_slots(db: Session, doctor_id: int, day: date) -> list[datetime]:
    ensure_doctor_exists(db, doctor_id)
    working_hours = get_working_hours_for_day(db, doctor_id, day)
    if not working_hours:
        return []

    all_slots = generate_slots_for_working_hours(day, working_hours)
    if not all_slots:
        return []

    # Fetch booked appointments for that doctor on that day in one query.
    day_start = datetime.combine(day, time.min)
    day_end = datetime.combine(day, time.max)
    stmt = select(Appointment.start_time).where(
        Appointment.doctor_id == doctor_id,
        Appointment.status == AppointmentStatus.BOOKED,
        Appointment.start_time >= day_start,
        Appointment.start_time <= day_end,
    )
    booked_starts = set(db.scalars(stmt).all())

    cutoff = now_naive() + timedelta(minutes=BOOKING_CUTOFF_MINUTES)

    available: list[datetime] = []
    for slot in all_slots:
        if slot in booked_starts:
            continue
        # Don't surface past or too-soon slots as "available" for booking.
        if slot < cutoff:
            continue
        available.append(slot)
    return available


def book_appointment(db: Session, *, doctor_id: int, patient_id: int, start: datetime) -> Appointment:
    validate_slot_alignment(start)
    validate_not_in_past(start)
    validate_booking_cutoff(start)

    doctor = ensure_doctor_exists(db, doctor_id)
    ensure_patient_exists(db, patient_id)
    validate_within_working_hours(db, doctor, start)
    assert_slot_available(db, doctor_id, start)

    appt = Appointment(
        doctor_id=doctor_id,
        patient_id=patient_id,
        start_time=start,
        end_time=slot_end(start),
        status=AppointmentStatus.BOOKED,
    )
    db.add(appt)
    try:
        db.commit()
    except Exception:
        db.rollback()
        # In case of race condition or concurrent insert.
        conflict = find_conflicting_appointment(db, doctor_id, start)
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This time slot is already booked for the selected doctor.",
            )
        raise
    db.refresh(appt)
    return appt


def cancel_appointment(db: Session, appointment_id: int, reason: str) -> Appointment:
    appt = get_appointment_or_404(db, appointment_id)
    if appt.status == AppointmentStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Appointment is already cancelled.",
        )
    appt.status = AppointmentStatus.CANCELLED
    appt.cancellation_reason = reason
    appt.updated_at = now_naive()
    db.add(appt)
    db.commit()
    db.refresh(appt)
    return appt


def reschedule_appointment(db: Session, appointment_id: int, new_start: datetime) -> Appointment:
    appt = get_appointment_or_404(db, appointment_id)
    if appt.status == AppointmentStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot reschedule a cancelled appointment.",
        )

    validate_slot_alignment(new_start)
    validate_not_in_past(new_start)
    validate_booking_cutoff(new_start)

    if appt.start_time == new_start:
        # No-op reschedule to same slot; treat as success.
        return appt

    doctor = ensure_doctor_exists(db, appt.doctor_id)
    validate_within_working_hours(db, doctor, new_start)
    assert_slot_available(db, appt.doctor_id, new_start, exclude_appointment_id=appt.id)

    appt.start_time = new_start
    appt.end_time = slot_end(new_start)
    appt.updated_at = now_naive()
    db.add(appt)
    try:
        db.commit()
    except Exception:
        db.rollback()
        conflict = find_conflicting_appointment(db, appt.doctor_id, new_start, exclude_appointment_id=appt.id)
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This time slot is already booked for the selected doctor.",
            )
        raise
    db.refresh(appt)
    return appt
