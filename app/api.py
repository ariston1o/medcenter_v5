"""Открытый JSON API (только чтение) — его видно на странице /docs."""
from fastapi import APIRouter

from . import db
from .common import DOCTOR_SQL, slot_states
from .public import get_doctor

router = APIRouter(prefix="/api")

# личные данные (email, телефон) наружу не отдаём
FIELDS = ("id", "full_name", "department", "specialization", "position", "category",
          "experience", "cabinet", "work_days", "start_time", "end_time", "slot_minutes")


def public_doctor(d):
    return {k: d[k] for k in FIELDS}


@router.get("/departments", tags=["Отделения"], summary="Список отделений")
def departments():
    return [dict(x) for x in db.query("SELECT id, name, description, floor FROM departments")]


@router.get("/doctors", tags=["Врачи"], summary="Список врачей (можно по отделению)")
def doctors(department_id: int | None = None):
    rows = db.query(DOCTOR_SQL + " WHERE u.is_active=1 ORDER BY u.full_name")
    return [public_doctor(d) for d in rows
            if department_id is None or d["department_id"] == department_id]


@router.get("/doctors/{doctor_id}", tags=["Врачи"], summary="Один врач")
def doctor(doctor_id: int):
    return public_doctor(get_doctor(doctor_id))


@router.get("/doctors/{doctor_id}/slots", tags=["Расписание"],
            summary="Занятое и свободное время на дату")
def slots(doctor_id: int, date: str):
    return dict(slot_states(get_doctor(doctor_id), date))
