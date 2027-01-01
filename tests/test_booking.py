from datetime import datetime, timedelta, time

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Appointment, AppointmentStatus
from .conftest import TestingSessionLocal, next_weekday, dt_on


def test_book_appointment_success(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": dt_on(day, 10, 0),
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["doctor_id"] == 1
    assert data["patient_id"] == 1
    assert data["status"] == "booked"
    assert data["start_time"].startswith(day.isoformat())
    assert data["end_time"].startswith(day.isoformat())


def test_book_appointment_double_booking_conflict(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": dt_on(day, 11, 0),
    }
    resp1 = client.post("/appointments", json=payload)
    assert resp1.status_code == 201

    payload2 = {
        "doctor_id": 1,
        "patient_id": 2,
        "start_time": dt_on(day, 11, 0),
    }
    resp2 = client.post("/appointments", json=payload2)
    assert resp2.status_code == 409
    assert "already booked" in resp2.json()["detail"].lower()


def test_book_appointment_outside_working_hours(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": dt_on(day, 7, 0),  # before 09:00
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 400
    assert "working hours" in resp.json()["detail"].lower()


def test_book_appointment_in_past(client):
    yesterday = (datetime.now() - timedelta(days=1)).date()
    # adjust to a weekday to avoid the "not working" error masking the past check? 
    # past check happens before working hours check
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": datetime.combine(yesterday, time(10, 0)).isoformat(),
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 400
    assert "past" in resp.json()["detail"].lower()


def test_book_appointment_misaligned_slot(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": dt_on(day, 10, 15),  # not on 00/30
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 422
    assert "30-minute" in resp.json()["detail"].lower()


def test_book_appointment_doctor_not_found(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 999,
        "patient_id": 1,
        "start_time": dt_on(day, 10, 0),
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 404
    assert "doctor" in resp.json()["detail"].lower()


def test_cancel_appointment_frees_slot(client):
    day = next_weekday(2)
    payload = {
        "doctor_id": 1,
        "patient_id": 1,
        "start_time": dt_on(day, 12, 0),
    }
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 201
    appt_id = resp.json()["id"]

    cancel = client.patch(f"/appointments/{appt_id}/cancel", json={"reason": "Patient sick"})
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert cancel.json()["cancellation_reason"] == "Patient sick"

    # Slot should be bookable again
    payload2 = {
        "doctor_id": 1,
        "patient_id": 2,
        "start_time": dt_on(day, 12, 0),
    }
    resp2 = client.post("/appointments", json=payload2)
    assert resp2.status_code == 201


def test_cancel_already_cancelled_returns_error(client):
    day = next_weekday(2)
    payload = {"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 13, 0)}
    resp = client.post("/appointments", json=payload)
    appt_id = resp.json()["id"]

    r1 = client.patch(f"/appointments/{appt_id}/cancel", json={"reason": "first"})
    assert r1.status_code == 200

    r2 = client.patch(f"/appointments/{appt_id}/cancel", json={"reason": "second"})
    assert r2.status_code == 409
    assert "already cancelled" in r2.json()["detail"].lower()


def test_reschedule_success_and_original_slot_freed(client):
    day = next_weekday(3)
    payload = {"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 9, 0)}
    resp = client.post("/appointments", json=payload)
    assert resp.status_code == 201
    appt_id = resp.json()["id"]

    # Reschedule to 9:30
    r = client.patch(f"/appointments/{appt_id}/reschedule", json={"start_time": dt_on(day, 9, 30)})
    assert r.status_code == 200
    assert r.json()["start_time"].startswith(datetime.combine(day, time(9, 30)).isoformat())

    # Original slot (9:00) should now be free
    payload2 = {"doctor_id": 1, "patient_id": 2, "start_time": dt_on(day, 9, 0)}
    resp2 = client.post("/appointments", json=payload2)
    assert resp2.status_code == 201


def test_reschedule_to_taken_slot_fails(client):
    day = next_weekday(3)
    # Book two slots
    r1 = client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 14, 0)})
    r2 = client.post("/appointments", json={"doctor_id": 1, "patient_id": 2, "start_time": dt_on(day, 14, 30)})
    assert r1.status_code == 201
    assert r2.status_code == 201

    # Try to reschedule first into second's slot
    appt_id = r1.json()["id"]
    r = client.patch(f"/appointments/{appt_id}/reschedule", json={"start_time": dt_on(day, 14, 30)})
    assert r.status_code == 409
    assert "already booked" in r.json()["detail"].lower()


def test_reschedule_cancelled_appointment_fails(client):
    day = next_weekday(3)
    r = client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 15, 0)})
    appt_id = r.json()["id"]
    client.patch(f"/appointments/{appt_id}/cancel", json={"reason": "no longer needed"})

    r2 = client.patch(f"/appointments/{appt_id}/reschedule", json={"start_time": dt_on(day, 15, 30)})
    assert r2.status_code == 409
    assert "cancelled" in r2.json()["detail"].lower()


def test_availability_excludes_booked_slots(client):
    day = next_weekday(4)
    # Book 10:00
    client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 10, 0)})

    resp = client.get(f"/doctors/1/availability", params={"date": day.isoformat()})
    assert resp.status_code == 200
    data = resp.json()
    slots = data["available_slots"]
    # 10:00 should not be present
    assert not any(s.startswith(dt_on(day, 10, 0)[:16]) for s in slots)
    # 10:30 should be present (if in future relative to cutoff; day is +4 so yes)
    assert any(s.startswith(dt_on(day, 10, 30)[:16]) for s in slots)


def test_availability_empty_for_non_working_day(client):
    # Find next Sunday
    d = next_weekday(1)
    while d.weekday() != 6:
        d += timedelta(days=1)
    resp = client.get("/doctors/1/availability", params={"date": d.isoformat()})
    assert resp.status_code == 200
    assert resp.json()["available_slots"] == []


def test_patient_upcoming_appointments_sorted(client):
    day = next_weekday(5)
    # Book in reverse order
    client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 11, 0)})
    client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 9, 30)})
    client.post("/appointments", json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 10, 0)})

    resp = client.get("/patients/1/appointments")
    assert resp.status_code == 200
    data = resp.json()
    times = [a["start_time"] for a in data]
    assert times == sorted(times)
    assert len(times) == 3


def test_db_unique_index_prevents_duplicate_booked_slot():
    """Even if the service check is bypassed, the DB rejects two booked rows for one slot."""
    day = next_weekday(3)
    start = datetime.combine(day, time(14, 0))
    db = TestingSessionLocal()
    try:
        db.add(
            Appointment(
                doctor_id=1,
                patient_id=1,
                start_time=start,
                end_time=start + timedelta(minutes=30),
                status=AppointmentStatus.BOOKED,
            )
        )
        db.commit()
        db.add(
            Appointment(
                doctor_id=1,
                patient_id=2,
                start_time=start,
                end_time=start + timedelta(minutes=30),
                status=AppointmentStatus.BOOKED,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_confirmation_emails_queued_on_book_and_cancel(client, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.routers.appointments.send_email",
        lambda to, subject, body: sent.append((to, subject)),
    )
    day = next_weekday(4)
    resp = client.post(
        "/appointments",
        json={"doctor_id": 1, "patient_id": 1, "start_time": dt_on(day, 10, 0)},
    )
    assert resp.status_code == 201
    appt_id = resp.json()["id"]
    resp = client.patch(f"/appointments/{appt_id}/cancel", json={"reason": "Schedule change"})
    assert resp.status_code == 200

    assert [s for _, s in sent] == ["Appointment confirmed", "Appointment cancelled"]
    assert all(to == "p1@example.com" for to, _ in sent)


def test_doctors_include_working_hours(client):
    resp = client.get("/doctors")
    assert resp.status_code == 200
    doctors = resp.json()
    assert len(doctors) == 1
    assert len(doctors[0]["working_hours"]) == 5
    assert doctors[0]["working_hours"][0]["start_time"] == "09:00:00"
