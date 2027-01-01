from __future__ import annotations

from datetime import datetime, date, time
from pydantic import BaseModel, Field, field_validator
from .models import AppointmentStatus


class WorkingHoursOut(BaseModel):
    day_of_week: int
    start_time: time
    end_time: time

    model_config = {"from_attributes": True}


class DoctorOut(BaseModel):
    id: int
    name: str
    specialty: str
    working_hours: list[WorkingHoursOut] = []

    model_config = {"from_attributes": True}


class PatientOut(BaseModel):
    id: int
    name: str
    email: str

    model_config = {"from_attributes": True}


class PatientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return v

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v


class AppointmentCreate(BaseModel):
    doctor_id: int = Field(gt=0)
    patient_id: int = Field(gt=0)
    start_time: datetime

    @field_validator("start_time")
    @classmethod
    def normalize_start_time(cls, v: datetime) -> datetime:
        # Treat incoming times as clinic-local naive datetimes.
        # If tz-aware, convert to local time then drop tzinfo.
        if v.tzinfo is not None:
            v = v.astimezone().replace(tzinfo=None)
        return v.replace(second=0, microsecond=0)


class AppointmentReschedule(BaseModel):
    start_time: datetime

    @field_validator("start_time")
    @classmethod
    def normalize_start_time(cls, v: datetime) -> datetime:
        if v.tzinfo is not None:
            v = v.astimezone().replace(tzinfo=None)
        return v.replace(second=0, microsecond=0)


class AppointmentCancel(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class AppointmentOut(BaseModel):
    id: int
    doctor_id: int
    patient_id: int
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    cancellation_reason: str | None = None

    model_config = {"from_attributes": True}


class AppointmentWithDetailsOut(AppointmentOut):
    doctor: DoctorOut
    patient: PatientOut


class AvailabilityResponse(BaseModel):
    doctor_id: int
    date: date
    slot_minutes: int = 30
    available_slots: list[datetime]


class ErrorResponse(BaseModel):
    detail: str
