"""Уведомления, техподдержка и медицинские документы."""
from datetime import date

from fastapi import APIRouter, HTTPException, Request

from . import db
from .common import (KINDS, current_user, flash, path_id, read_form, redirect, render, require,
                     text, valid_date)

router = APIRouter()


# ---------- Уведомления ----------

@router.get("/notifications")
async def notifications(request: Request):
    user = require(request)
    rows = db.query("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100",
                    (user["id"],))
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (user["id"],))
    return render(request, "notifications.html", rows=rows)


@router.get("/api/unread")
async def unread(request: Request):
    user = current_user(request)
    n = db.one("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0",
               (user["id"],))[0] if user else 0
    return {"count": n}


# ---------- Техподдержка ----------

TICKET_SQL = "SELECT t.*, u.full_name, u.role, u.email FROM tickets t JOIN users u ON u.id=t.user_id"


@router.get("/support")
async def support(request: Request):
    user = require(request)
    if user["role"] == "admin":
        rows = db.query(TICKET_SQL + " ORDER BY t.status='closed', t.status='answered', t.id DESC")
    else:
        rows = db.query(TICKET_SQL + " WHERE t.user_id=? ORDER BY t.id DESC", (user["id"],))
    return render(request, "support.html", rows=rows)


@router.post("/support")
async def new_ticket(request: Request):
    user = require(request, "patient", "doctor")
    form = await read_form(request)
    subject, body = text(form, "subject")[:100], text(form, "body")[:2000]
    if not subject or not body:
        flash(request, "Заполните тему и сообщение", "danger")
        return redirect("/support")
    with db.connect() as con:
        ticket = con.execute("INSERT INTO tickets(user_id,subject) VALUES (?,?)",
                             (user["id"], subject)).lastrowid
        con.execute("INSERT INTO messages(ticket_id,author_id,body) VALUES (?,?,?)",
                    (ticket, user["id"], body))
    flash(request, "Обращение отправлено администратору")
    return redirect(f"/support/{ticket}")


def get_ticket(request, user):
    row = db.one(TICKET_SQL + " WHERE t.id=?", (path_id(request),))
    if not row or (user["role"] != "admin" and row["user_id"] != user["id"]):
        raise HTTPException(404, "Обращение не найдено")
    return row


@router.get("/support/{item_id:int}")
async def ticket_page(request: Request):
    user = require(request)
    ticket = get_ticket(request, user)
    msgs = db.query("SELECT m.*, u.full_name, u.role FROM messages m LEFT JOIN users u"
                    " ON u.id=m.author_id WHERE ticket_id=? ORDER BY m.id", (ticket["id"],))
    return render(request, "support_ticket.html", t=ticket, msgs=msgs)


@router.post("/support/{item_id:int}")
async def reply(request: Request):
    user = require(request)
    form = await read_form(request)
    ticket = get_ticket(request, user)
    body = text(form, "body")[:2000]
    if text(form, "action") == "close":
        db.execute("UPDATE tickets SET status='closed' WHERE id=?", (ticket["id"],))
        flash(request, "Обращение закрыто")
    elif body:
        db.execute("INSERT INTO messages(ticket_id,author_id,body) VALUES (?,?,?)",
                   (ticket["id"], user["id"], body))
        db.execute("UPDATE tickets SET status=? WHERE id=?",
                   ("answered" if user["role"] == "admin" else "open", ticket["id"]))
    return redirect(f"/support/{ticket['id']}")


# ---------- Мои данные и документы ----------

@router.get("/patient/data")
async def my_data(request: Request):
    user = require(request, "patient")
    info = db.one("SELECT * FROM patient_info WHERE user_id=?", (user["id"],))
    records = db.query("SELECT r.*, u.full_name AS author FROM records r LEFT JOIN users u"
                       " ON u.id=r.author_id WHERE patient_id=? ORDER BY date DESC, r.id DESC",
                       (user["id"],))
    visits = db.query("SELECT a.*, u.full_name AS doctor_name, d.specialization FROM appointments a"
                      " JOIN doctors d ON d.id=a.doctor_id JOIN users u ON u.id=d.user_id"
                      " WHERE patient_id=? ORDER BY date DESC, time DESC", (user["id"],))
    return render(request, "my_data.html", info=info or {}, records=records, visits=visits)


@router.post("/patient/data")
async def save_data(request: Request):
    user = require(request, "patient")
    form = await read_form(request)
    keys = ("address", "clinic", "blood_group", "allergies", "insurance")
    old = db.one("SELECT * FROM patient_info WHERE user_id=?", (user["id"],))
    values = {k: old[k] if old else "" for k in keys}
    # пациент сам меняет только адрес и аллергии
    for k in ("address", "allergies"):
        values[k] = text(form, k)[:200]
    db.execute("INSERT OR REPLACE INTO patient_info VALUES (?,?,?,?,?,?)",
               (user["id"], *values.values()))
    flash(request, "Данные сохранены")
    return redirect("/patient/data")


@router.get("/records/{item_id:int}")
async def record_page(request: Request):
    user = require(request, "patient")
    row = db.one("SELECT r.*, u.full_name AS author FROM records r LEFT JOIN users u"
                 " ON u.id=r.author_id WHERE r.id=? AND patient_id=?",
                 (path_id(request), user["id"]))
    if not row:
        raise HTTPException(404, "Документ не найден")
    return render(request, "record.html", r=row)


@router.post("/doctor/appointments/{item_id:int}/record")
async def add_record(request: Request):
    user = require(request, "doctor")
    form = await read_form(request)
    row = db.one("SELECT a.* FROM appointments a JOIN doctors d ON d.id=a.doctor_id"
                 " WHERE a.id=? AND d.user_id=? AND a.status<>'cancelled'",
                 (path_id(request), user["id"]))
    if not row:
        raise HTTPException(404, "Запись не найдена")
    kind, title, content = text(form, "kind"), text(form, "title")[:100], text(form, "content")[:2000]
    valid_to = text(form, "valid_to")
    if kind not in KINDS or not title or not content or (valid_to and not valid_date(valid_to)):
        flash(request, "Заполните тип, название и содержание документа", "danger")
    else:
        db.execute("INSERT INTO records(patient_id,author_id,kind,title,content,date,valid_to)"
                   " VALUES (?,?,?,?,?,?,?)", (row["patient_id"], user["id"], kind, title,
                                              content, date.today().isoformat(), valid_to))
        flash(request, "Документ добавлен пациенту")
    return redirect(f"/doctor/appointments/{row['id']}")
