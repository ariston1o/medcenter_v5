"""Главная, регистрация, вход, страница врача и запись."""
import sqlite3
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Request

from . import db
from .common import (WEEKDAYS, DOCTOR_SQL, HOME, check_person, current_user, flash, free_slots, nearest_slot, slot_states,
                     next_days, path_id, read_form, redirect, render, require, text)
from .security import hash_password, verify_password

router = APIRouter()


@router.get("/")
async def index(request: Request):
    q = request.query_params.get("q", "").strip()
    dep = request.query_params.get("dep", "")
    doctors = db.query(DOCTOR_SQL + " WHERE u.is_active=1 ORDER BY u.full_name")
    departments = db.query("SELECT * FROM departments ORDER BY id")
    counts = {x["id"]: sum(d["department_id"] == x["id"] for d in doctors) for x in departments}
    total = len(doctors)
    # Фильтр в Python: SQLite не умеет сравнивать кириллицу без учёта регистра
    if q:
        doctors = [d for d in doctors if q.casefold() in
                   f"{d['full_name']} {d['specialization']} {d['department']}".casefold()]
    if dep:
        doctors = [d for d in doctors if str(d["department_id"]) == dep]
    shown = departments
    if q or dep:
        found = {d["department_id"] for d in doctors}
        shown = [x for x in departments if x["id"] in found]
    return render(request, "index.html", shown=shown, doctors=doctors, departments=departments, counts=counts,
                  total=total, q=q, dep=dep, nearest={d["id"]: nearest_slot(d) for d in doctors})


@router.get("/schedule")
async def board(request: Request):
    """Расписание всех врачей на неделю."""
    days = [date.today() + timedelta(days=i) for i in range(7)]
    rows = []
    for d in db.query(DOCTOR_SQL + " WHERE u.is_active=1 ORDER BY dp.id, u.full_name"):
        cells = []
        for day in days:
            states = [s for _, s in slot_states(d, day.isoformat())]
            cells.append((day.isoformat(), bool(states), states.count("free")))
        rows.append((d, cells))
    headers = [f"{WEEKDAYS[x.weekday()]} {x:%d.%m}" for x in days]
    return render(request, "board.html", rows=rows, headers=headers)


def get_doctor(doctor_id):
    doctor = db.one(DOCTOR_SQL + " WHERE d.id=? AND u.is_active=1", (doctor_id,))
    if not doctor:
        raise HTTPException(404, "Врач не найден")
    return doctor


@router.get("/doctors/{item_id:int}")
async def doctor_page(request: Request):
    doctor = get_doctor(path_id(request))
    days = next_days(doctor)
    day = request.query_params.get("date")
    if not day:  # первый день, где есть свободное время
        day = next((d for d, _ in days if free_slots(doctor, d)), days[0][0] if days else "")
    return render(request, "doctor_page.html", doctor=doctor, days=days, day=day,
                  slots=slot_states(doctor, day),
                  reviews=db.query(
                      "SELECT r.* FROM reviews r JOIN appointments a ON a.id=r.appointment_id"
                      " WHERE a.doctor_id=? ORDER BY a.date DESC LIMIT 5", (doctor["id"],)))


@router.post("/doctors/{item_id:int}")
async def book(request: Request):
    user = require(request, "patient")
    form = await read_form(request)
    doctor = get_doctor(path_id(request))
    day, time = text(form, "date"), text(form, "time")
    if time not in free_slots(doctor, day):
        flash(request, "Это время недоступно. Выберите другое.", "danger")
        return redirect(f"/doctors/{doctor['id']}")
    try:
        db.execute(
            "INSERT INTO appointments(patient_id,doctor_id,date,time,reason) VALUES (?,?,?,?,?)",
            (user["id"], doctor["id"], day, time, text(form, "reason")[:500]),
        )
    except sqlite3.IntegrityError:
        flash(request, "Время уже занято или у вас есть запись на этот час.", "danger")
        return redirect(f"/doctors/{doctor['id']}?date={day}")
    flash(request, "Вы записаны на приём!")
    return redirect("/patient")


@router.get("/register")
async def register_page(request: Request):
    return render(request, "register.html", data={})


@router.post("/register")
async def register(request: Request):
    form = await read_form(request)
    data = {k: text(form, k) for k in ("full_name", "email", "phone", "iin", "birth_date")}
    data["email"] = data["email"].lower()
    password = str(form.get("password", ""))
    error = check_person(data["email"], data["full_name"], data["iin"], data["birth_date"])
    if not error and len(password) < 6:
        error = "Пароль должен быть не короче 6 символов"
    if not error:
        try:
            uid = db.execute(
                "INSERT INTO users(email,password_hash,role,full_name,phone,iin,birth_date)"
                " VALUES (?,?,'patient',?,?,?,?)",
                (data["email"], hash_password(password), data["full_name"],
                 data["phone"], data["iin"], data["birth_date"]),
            )
        except sqlite3.IntegrityError:
            error = "Пользователь с таким email или ИИН уже есть"
    if error:
        return render(request, "register.html", data=data, error=error)
    request.session.clear()
    request.session["uid"] = uid
    flash(request, "Регистрация прошла успешно")
    return redirect("/patient")


@router.get("/login")
async def login_page(request: Request):
    user = current_user(request)
    if user:
        return redirect(HOME[user["role"]])
    return render(request, "login.html")


@router.post("/login")
async def login(request: Request):
    form = await read_form(request)
    user = db.one("SELECT * FROM users WHERE email=?", (text(form, "email").lower(),))
    if (not user or not user["is_active"]
            or not verify_password(str(form.get("password", "")), user["password_hash"])):
        return render(request, "login.html", error="Неверный email или пароль")
    request.session.clear()
    request.session["uid"] = user["id"]
    return redirect(HOME[user["role"]])


@router.post("/logout")
async def logout(request: Request):
    await read_form(request)
    request.session.clear()
    return redirect("/")
