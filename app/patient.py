"""Личный кабинет пациента."""
import sqlite3

from fastapi import APIRouter, HTTPException, Request

from . import db
from .common import (ACTIVE, APPOINTMENT_SQL, DOCTOR_SQL, check_person, flash, free_slots, slot_states,
                     next_days, path_id, read_form, redirect, render, require, text)
from .security import hash_password, verify_password

router = APIRouter()


@router.get("/patient")
async def cabinet(request: Request):
    user = require(request, "patient")
    rows = db.query(APPOINTMENT_SQL + " WHERE a.patient_id=? ORDER BY a.date, a.time",
                    (user["id"],))
    upcoming = [r for r in rows if r["status"] in ACTIVE]
    history = [r for r in rows if r["status"] not in ACTIVE][::-1]
    rated = {r["appointment_id"]: r["rating"] for r in db.query("SELECT * FROM reviews")}
    return render(request, "patient.html", upcoming=upcoming, history=history, rated=rated)


def own_active(request, user):
    row = db.one(APPOINTMENT_SQL + " WHERE a.id=? AND a.patient_id=?",
                 (path_id(request), user["id"]))
    if not row or row["status"] not in ACTIVE:
        raise HTTPException(404, "Активная запись не найдена")
    return row


@router.post("/patient/appointments/{item_id:int}/cancel")
async def cancel(request: Request):
    user = require(request, "patient")
    await read_form(request)
    row = own_active(request, user)
    db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (row["id"],))
    flash(request, "Запись отменена")
    return redirect("/patient")


@router.get("/patient/appointments/{item_id:int}/move")
async def move_page(request: Request):
    user = require(request, "patient")
    row = own_active(request, user)
    doctor = db.one(DOCTOR_SQL + " WHERE d.id=?", (row["doctor_id"],))
    days = next_days(doctor)
    day = request.query_params.get("date") or (days[0][0] if days else "")
    return render(request, "move.html", a=row, days=days, day=day,
                  slots=slot_states(doctor, day, row["id"]))


@router.post("/patient/appointments/{item_id:int}/move")
async def move(request: Request):
    user = require(request, "patient")
    form = await read_form(request)
    row = own_active(request, user)
    doctor = db.one(DOCTOR_SQL + " WHERE d.id=? AND u.is_active=1", (row["doctor_id"],))
    day, time = text(form, "date"), text(form, "time")
    back = f"/patient/appointments/{row['id']}/move"
    if not doctor or time not in free_slots(doctor, day, row["id"]):
        flash(request, "Это время недоступно", "danger")
        return redirect(back)
    try:
        db.execute("UPDATE appointments SET date=?, time=?, status='booked' WHERE id=?",
                   (day, time, row["id"]))
    except sqlite3.IntegrityError:
        flash(request, "У вас уже есть запись на это время", "danger")
        return redirect(back)
    flash(request, "Запись перенесена")
    return redirect("/patient")


@router.post("/patient/appointments/{item_id:int}/review")
async def review(request: Request):
    user = require(request, "patient")
    form = await read_form(request)
    row = db.one("SELECT * FROM appointments WHERE id=? AND patient_id=? AND status='completed'",
                 (path_id(request), user["id"]))
    rating = text(form, "rating")
    if not row or rating not in ("1", "2", "3", "4", "5"):
        raise HTTPException(400, "Оценить можно только свой завершённый приём")
    db.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?)",
               (row["id"], int(rating), text(form, "comment")[:300]))
    flash(request, "Спасибо за оценку!")
    return redirect("/patient")


@router.get("/patient/appointments/{item_id:int}/ticket")
async def ticket(request: Request):
    user = require(request, "patient")
    return render(request, "ticket.html", a=own_active(request, user))


@router.get("/profile")
async def profile_page(request: Request):
    require(request)
    return render(request, "profile.html")


@router.post("/profile")
async def profile(request: Request):
    user = require(request)
    form = await read_form(request)
    name, phone = text(form, "full_name"), text(form, "phone")
    old, new = str(form.get("old_password", "")), str(form.get("new_password", ""))
    error = check_person(user["email"], name)
    if not error and new:
        if len(new) < 6:
            error = "Новый пароль должен быть не короче 6 символов"
        elif not verify_password(old, user["password_hash"]):
            error = "Текущий пароль указан неверно"
    if error:
        flash(request, error, "danger")
    else:
        db.execute("UPDATE users SET full_name=?, phone=?, password_hash=? WHERE id=?",
                   (name, phone, hash_password(new) if new else user["password_hash"], user["id"]))
        flash(request, "Данные сохранены")
    return redirect("/profile")
