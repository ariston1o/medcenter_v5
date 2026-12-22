"""Личный кабинет врача."""
from datetime import date

from fastapi import APIRouter, HTTPException, Request

from . import db
from .common import (APPOINTMENT_SQL, DOCTOR_SQL, STATUSES, flash, parse_schedule, path_id,
                     read_form, redirect, render, require, text, valid_date)

router = APIRouter()


def me(request):
    user = require(request, "doctor")
    doctor = db.one(DOCTOR_SQL + " WHERE d.user_id=?", (user["id"],))
    if not doctor:
        raise HTTPException(404, "Профиль врача не найден")
    return doctor


@router.get("/doctor")
async def cabinet(request: Request):
    doctor = me(request)
    scope = request.query_params.get("scope", "day")
    day = request.query_params.get("date", "")
    if not valid_date(day):
        day = date.today().isoformat()
    sql, args = APPOINTMENT_SQL + " WHERE a.doctor_id=?", [doctor["id"]]
    if scope == "upcoming":
        sql += " AND a.date>=? AND a.status IN ('booked','confirmed')"
        args.append(date.today().isoformat())
    elif scope != "all":
        sql += " AND a.date=?"
        args.append(day)
    rows = db.query(sql + " ORDER BY a.date, a.time", args)
    return render(request, "doctor.html", doctor=doctor, rows=rows, day=day, scope=scope)


def own(request, doctor):
    row = db.one(APPOINTMENT_SQL + " WHERE a.id=? AND a.doctor_id=?",
                 (path_id(request), doctor["id"]))
    if not row:
        raise HTTPException(404, "Запись не найдена")
    return row


@router.get("/doctor/appointments/{item_id:int}")
async def visit_page(request: Request):
    doctor = me(request)
    row = own(request, doctor)
    patient = db.one("SELECT * FROM users WHERE id=?", (row["patient_id"],))
    history = db.query(
        APPOINTMENT_SQL + " WHERE a.patient_id=? AND a.id<>? AND a.status='completed'"
        " ORDER BY a.date DESC, a.time DESC", (patient["id"], row["id"]))
    return render(request, "visit.html", a=row, patient=patient, history=history)


@router.post("/doctor/appointments/{item_id:int}")
async def visit_save(request: Request):
    doctor = me(request)
    form = await read_form(request)
    row = own(request, doctor)
    status = text(form, "status")
    diagnosis, treatment = text(form, "diagnosis"), text(form, "treatment")
    back = f"/doctor/appointments/{row['id']}"
    if status not in STATUSES:
        raise HTTPException(400, "Неизвестный статус")
    if row["status"] == "cancelled":
        flash(request, "Отменённую запись может изменить только администратор", "danger")
        return redirect(back)
    if status in ("completed", "no_show") and row["date"] > date.today().isoformat():
        flash(request, "Нельзя закрыть приём, который ещё не наступил", "danger")
        return redirect(back)
    if status == "completed" and not diagnosis:
        flash(request, "Чтобы завершить приём, заполните диагноз", "danger")
        return redirect(back)
    db.execute("UPDATE appointments SET status=?, diagnosis=?, treatment=? WHERE id=?",
               (status, diagnosis, treatment, row["id"]))
    flash(request, "Приём сохранён")
    return redirect(back)


@router.get("/doctor/schedule")
async def schedule_page(request: Request):
    return render(request, "schedule.html", doctor=me(request))


@router.post("/doctor/schedule")
async def schedule_save(request: Request):
    doctor = me(request)
    form = await read_form(request)
    values, error = parse_schedule(form)
    if error:
        flash(request, error, "danger")
    else:
        db.execute("UPDATE doctors SET work_days=?, start_time=?, end_time=?, slot_minutes=?"
                   " WHERE id=?", (*values, doctor["id"]))
        flash(request, "График сохранён. Уже созданные записи не изменились.")
    return redirect("/doctor/schedule")
