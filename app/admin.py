"""Админ-панель: статистика, записи, пользователи, врачи."""
import csv
import io
import sqlite3
from datetime import date

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from . import db
from .common import (PROFILE_FIELDS, APPOINTMENT_SQL, DOCTOR_SQL, ROLES, STATUSES, check_person, flash,
                     parse_schedule, path_id, read_form, redirect, render, require, text,
                     valid_date, valid_time)
from .security import hash_password

router = APIRouter()


@router.get("/admin")
async def dashboard(request: Request):
    require(request, "admin")
    count = lambda sql, args=(): db.one(sql, args)[0]
    stats = {
        "Пациентов": count("SELECT COUNT(*) FROM users WHERE role='patient'"),
        "Врачей": count("SELECT COUNT(*) FROM doctors"),
        "Всего записей": count("SELECT COUNT(*) FROM appointments"),
        "Записей на сегодня": count(
            "SELECT COUNT(*) FROM appointments WHERE date=? AND status<>'cancelled'",
            (date.today().isoformat(),)),
    }
    by_status = {r["status"]: r["n"] for r in db.query(
        "SELECT status, COUNT(*) AS n FROM appointments GROUP BY status")}
    load = db.query(
        "SELECT u.full_name, d.specialization, COUNT(a.id) AS n FROM doctors d"
        " JOIN users u ON u.id=d.user_id"
        " LEFT JOIN appointments a ON a.doctor_id=d.id AND a.status<>'cancelled'"
        " GROUP BY d.id ORDER BY n DESC")
    latest = db.query(APPOINTMENT_SQL + " ORDER BY a.id DESC LIMIT 8")
    return render(request, "admin_dashboard.html", stats=stats, by_status=by_status,
                  load=load, latest=latest)


# ---------- Записи ----------

def filtered(params):
    sql, args = APPOINTMENT_SQL + " WHERE 1=1", []
    for key, column in (("status", "a.status"), ("doctor", "a.doctor_id"), ("date", "a.date")):
        if params.get(key):
            sql += f" AND {column}=?"
            args.append(params[key])
    rows = db.query(sql + " ORDER BY a.date DESC, a.time DESC", args)
    q = params.get("q", "").strip().casefold()
    if q:
        rows = [r for r in rows if q in f"{r['patient_name']} {r['patient_iin']}".casefold()]
    return rows


def all_doctors():
    return db.query(DOCTOR_SQL + " ORDER BY u.full_name")


@router.get("/admin/appointments")
async def appointments(request: Request):
    require(request, "admin")
    params = dict(request.query_params)
    return render(request, "admin_appointments.html", rows=filtered(params), f=params,
                  doctors=all_doctors(), query_string=request.url.query)


@router.get("/admin/appointments.csv")
async def export(request: Request):
    require(request, "admin")
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["№", "Дата", "Время", "Пациент", "ИИН", "Врач", "Специальность", "Статус"])
    safe = lambda s: "'" + s if s.startswith(("=", "+", "-", "@")) else s  # защита Excel
    for r in filtered(dict(request.query_params)):
        writer.writerow([r["id"], r["date"], r["time"], safe(r["patient_name"]), r["patient_iin"],
                         safe(r["doctor_name"]), safe(r["specialization"]),
                         STATUSES[r["status"]][0]])
    return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=appointments.csv"})


def appointment_form(request, a, error=None):
    patients = db.query("SELECT * FROM users WHERE role='patient' ORDER BY full_name")
    return render(request, "admin_appointment.html", a=a, patients=patients,
                  doctors=all_doctors(), error=error)


async def save_appointment(request, item_id=None):
    form = await read_form(request)
    keys = ("patient_id", "doctor_id", "date", "time", "status", "reason",
            "diagnosis", "treatment")
    a = {k: text(form, k) for k in keys}
    a["id"] = item_id
    error = None
    if not db.one("SELECT 1 FROM users WHERE id=? AND role='patient'", (a["patient_id"],)):
        error = "Выберите пациента"
    elif not db.one("SELECT 1 FROM doctors WHERE id=?", (a["doctor_id"],)):
        error = "Выберите врача"
    elif not (valid_date(a["date"]) and valid_time(a["time"])):
        error = "Проверьте дату и время"
    elif a["status"] not in STATUSES:
        error = "Выберите статус"
    if not error:
        values = [a[k] for k in keys]
        try:
            if item_id:
                db.execute(f"UPDATE appointments SET {', '.join(k + '=?' for k in keys)}"
                           " WHERE id=?", (*values, item_id))
            else:
                db.execute(f"INSERT INTO appointments({','.join(keys)})"
                           f" VALUES ({','.join('?' * len(keys))})", values)
        except sqlite3.IntegrityError:
            error = "У врача или пациента уже есть запись на это время"
    if error:
        return appointment_form(request, a, error)
    flash(request, "Запись сохранена")
    return redirect("/admin/appointments")


def get_appointment(item_id):
    row = db.one("SELECT * FROM appointments WHERE id=?", (item_id,))
    if not row:
        raise HTTPException(404, "Запись не найдена")
    return row


@router.get("/admin/appointments/new")
async def new_appointment(request: Request):
    require(request, "admin")
    return appointment_form(request, {"status": "booked", "date": date.today().isoformat()})


@router.post("/admin/appointments/new")
async def create_appointment(request: Request):
    require(request, "admin")
    return await save_appointment(request)


@router.get("/admin/appointments/{item_id:int}")
async def edit_appointment(request: Request):
    require(request, "admin")
    return appointment_form(request, dict(get_appointment(path_id(request))))


@router.post("/admin/appointments/{item_id:int}")
async def update_appointment(request: Request):
    require(request, "admin")
    return await save_appointment(request, get_appointment(path_id(request))["id"])


@router.post("/admin/appointments/{item_id:int}/delete")
async def delete_appointment(request: Request):
    require(request, "admin")
    await read_form(request)
    db.execute("DELETE FROM appointments WHERE id=?", (path_id(request),))
    flash(request, "Запись удалена")
    return redirect("/admin/appointments")


# ---------- Пользователи и врачи ----------

USER_SQL = """
SELECT u.*, d.department_id, d.education, d.position, d.category, d.degree, d.residency, d.courses, d.languages, d.services, d.career, d.specialization, d.cabinet, d.experience, d.about, d.work_days,
       d.start_time, d.end_time, d.slot_minutes
FROM users u LEFT JOIN doctors d ON d.user_id = u.id
"""

DEFAULT_DOCTOR = {"work_days": "0,1,2,3,4", "start_time": "09:00", "end_time": "17:00",
                  "slot_minutes": 30, "experience": 0, "is_active": 1}


@router.get("/admin/users")
async def users(request: Request):
    require(request, "admin")
    role = request.query_params.get("role", "")
    q = request.query_params.get("q", "").strip()
    rows = db.query(USER_SQL + " ORDER BY u.role, u.full_name")
    if role in ROLES:
        rows = [r for r in rows if r["role"] == role]
    if q:
        rows = [r for r in rows
                if q.casefold() in f"{r['full_name']} {r['email']} {r['iin']}".casefold()]
    return render(request, "admin_users.html", rows=rows, role=role, q=q)


def get_user(item_id):
    row = db.one(USER_SQL + " WHERE u.id=?", (item_id,))
    if not row:
        raise HTTPException(404, "Пользователь не найден")
    return dict(row)


async def save_user(request, admin, old=None):
    form = await read_form(request)
    keys = ("email", "full_name", "phone", "iin", "birth_date")
    u = {k: text(form, k) for k in keys}
    u["email"] = u["email"].lower()
    # Роль задаётся только при создании, чтобы не потерять записи
    role = old["role"] if old else text(form, "role")
    u.update(id=old["id"] if old else None, role=role,
             is_active=1 if form.get("is_active") else 0)
    password = str(form.get("password", ""))
    error = check_person(u["email"], u["full_name"], u["iin"], u["birth_date"])
    if not error and role not in ROLES:
        error = "Выберите роль"
    if not error and (password or not old) and len(password) < 6:
        error = "Пароль должен быть не короче 6 символов"
    if not error and old and old["id"] == admin["id"] and not u["is_active"]:
        error = "Нельзя заблокировать самого себя"

    schedule = None
    doc = {k: text(form, k) for k in ("specialization", "cabinet", "experience", "about",
                                      "department_id", *PROFILE_FIELDS)}
    if role == "doctor":
        schedule, schedule_error = parse_schedule(form)
        u.update(doc)
        u.update(work_days=",".join(x for x in "0123456" if form.get(f"day{x}")),
                 start_time=text(form, "start_time"), end_time=text(form, "end_time"),
                 slot_minutes=text(form, "slot_minutes"))
        if not error and not doc["specialization"]:
            error = "Укажите специальность врача"
        if not error and not (doc["experience"] or "0").isdecimal():
            error = "Стаж должен быть числом"
        if not error and not db.one("SELECT 1 FROM departments WHERE id=?", (doc["department_id"],)):
            error = "Выберите отделение"
        error = error or schedule_error

    if not error:
        try:
            with db.connect() as con:  # пользователь и профиль врача сохраняются вместе
                base = [u[k] for k in keys] + [u["is_active"]]
                if old:
                    uid = old["id"]
                    con.execute("UPDATE users SET email=?,full_name=?,phone=?,iin=?,birth_date=?,"
                                "is_active=? WHERE id=?", (*base, uid))
                    if password:
                        con.execute("UPDATE users SET password_hash=? WHERE id=?",
                                    (hash_password(password), uid))
                else:
                    uid = con.execute(
                        "INSERT INTO users(email,full_name,phone,iin,birth_date,is_active,"
                        "role,password_hash) VALUES (?,?,?,?,?,?,?,?)",
                        (*base, role, hash_password(password))).lastrowid
                if role == "doctor":
                    values = (doc["specialization"], doc["cabinet"],
                              int(doc["experience"] or 0), doc["about"], *schedule)
                    con.execute(
                        "INSERT INTO doctors(user_id,specialization,cabinet,experience,about,"
                        "work_days,start_time,end_time,slot_minutes) VALUES (?,?,?,?,?,?,?,?,?)"
                        " ON CONFLICT(user_id) DO UPDATE SET "
                        "specialization=excluded.specialization, cabinet=excluded.cabinet,"
                        "experience=excluded.experience, about=excluded.about,"
                        "work_days=excluded.work_days, start_time=excluded.start_time,"
                        "end_time=excluded.end_time, slot_minutes=excluded.slot_minutes",
                        (uid, *values))
                    con.execute("UPDATE doctors SET department_id=?, "
                                + ", ".join(f"{k}=?" for k in PROFILE_FIELDS) + " WHERE user_id=?",
                                (doc["department_id"], *(doc[k] for k in PROFILE_FIELDS), uid))
        except sqlite3.IntegrityError:
            error = "Пользователь с таким email или ИИН уже есть"
    if error:
        return render(request, "admin_user.html", u=u, error=error)
    flash(request, "Пользователь сохранён")
    return redirect("/admin/users")


@router.get("/admin/users/new")
async def new_user(request: Request):
    require(request, "admin")
    role = request.query_params.get("role", "patient")
    return render(request, "admin_user.html", u={**DEFAULT_DOCTOR, "role": role})


@router.post("/admin/users/new")
async def create_user(request: Request):
    admin = require(request, "admin")
    return await save_user(request, admin)


@router.get("/admin/users/{item_id:int}")
async def edit_user(request: Request):
    require(request, "admin")
    return render(request, "admin_user.html", u=get_user(path_id(request)))


@router.post("/admin/users/{item_id:int}")
async def update_user(request: Request):
    admin = require(request, "admin")
    return await save_user(request, admin, get_user(path_id(request)))


@router.post("/admin/users/{item_id:int}/delete")
async def delete_user(request: Request):
    admin = require(request, "admin")
    await read_form(request)
    uid = path_id(request)
    if uid == admin["id"]:
        flash(request, "Нельзя удалить самого себя", "danger")
    else:
        db.execute("DELETE FROM users WHERE id=?", (uid,))
        flash(request, "Пользователь и связанные записи удалены")
    return redirect("/admin/users")
