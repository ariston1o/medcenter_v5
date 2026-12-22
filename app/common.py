"""Общие функции: пользователи, шаблоны, формы, расписание."""
import re
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import db

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))

STATUSES = {
    "booked": ("Ожидает", "warning"),
    "confirmed": ("Подтверждена", "primary"),
    "completed": ("Завершена", "success"),
    "cancelled": ("Отменена", "secondary"),
    "no_show": ("Неявка", "danger"),
}
ACTIVE = ("booked", "confirmed")
ROLES = {"patient": "Пациент", "doctor": "Врач", "admin": "Администратор"}
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
HOME = {"patient": "/patient", "doctor": "/doctor", "admin": "/admin"}


def ru_date(value):
    try:
        return date.fromisoformat(value).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return value or "—"


templates.env.filters["ru_date"] = ru_date
KINDS = {"analysis": "Анализы", "prescription": "Рецепты",
         "certificate": "Справки", "sick_leave": "Больничные"}
TICKETS = {"open": ("Открыто", "warning"), "answered": ("Есть ответ", "primary"),
           "closed": ("Закрыто", "secondary")}
PROFILE_FIELDS = {"position": "Должность", "category": "Квалификационная категория",
                  "degree": "Учёная степень", "education": "Образование", "residency": "Резидентура",
                  "courses": "Повышение квалификации", "languages": "Языки приёма",
                  "services": "Услуги", "career": "Опыт работы"}
templates.env.globals.update(KINDS=KINDS, TICKETS=TICKETS, PROFILE_FIELDS=PROFILE_FIELDS)
templates.env.globals.update(departments_list=lambda: db.query("SELECT * FROM departments ORDER BY id"),
                             STATUSES=STATUSES, ROLES=ROLES, WEEKDAYS=WEEKDAYS, HOME=HOME)

APPOINTMENT_SQL = """
SELECT a.*, p.full_name AS patient_name, p.phone AS patient_phone, p.iin AS patient_iin,
       u.full_name AS doctor_name, d.specialization, d.cabinet
FROM appointments a
JOIN users p ON p.id = a.patient_id
JOIN doctors d ON d.id = a.doctor_id
JOIN users u ON u.id = d.user_id
"""

DOCTOR_SQL = """
SELECT d.*, u.full_name, u.email, u.phone, u.is_active,
       dp.name AS department, dp.floor,
       (SELECT ROUND(AVG(r.rating), 1) FROM reviews r JOIN appointments a ON a.id = r.appointment_id
        WHERE a.doctor_id = d.id) AS rating
FROM doctors d JOIN users u ON u.id = d.user_id
LEFT JOIN departments dp ON dp.id = d.department_id
"""


def current_user(request: Request):
    uid = request.session.get("uid")
    if not uid:
        return None
    return db.one("SELECT * FROM users WHERE id=? AND is_active=1", (uid,))


def require(request: Request, *roles):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Войдите в систему")
    if roles and user["role"] not in roles:
        raise HTTPException(403, "Нет доступа к этой странице")
    return user


def csrf_token(request: Request):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_hex(16)
    return request.session["csrf"]


async def read_form(request: Request):
    """Читает форму и проверяет защиту от CSRF."""
    form = await request.form()
    token = request.session.get("csrf")
    if not token or form.get("csrf") != token:
        raise HTTPException(403, "Форма устарела. Обновите страницу и повторите.")
    return form


def text(form, name):
    return str(form.get(name, "")).strip()


def flash(request: Request, message: str, kind: str = "success"):
    request.session["flash"] = [message, kind]


def redirect(url: str):
    return RedirectResponse(url, status_code=303)


def render(request: Request, name: str, **ctx):
    me = current_user(request)
    ctx.update(
        unread=db.one("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0",
                      (me["id"],))[0] if me else 0,
        user=me,
        csrf=csrf_token(request),
        flash=request.session.pop("flash", None),
        today=date.today().isoformat(),
    )
    return templates.TemplateResponse(request, name, ctx)


def path_id(request: Request):
    return int(request.path_params["item_id"])


def valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def valid_time(value):
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value))


def slot_states(doctor, day: str, exclude_id: int = 0):
    """Все слоты врача на дату: [(время, 'free' | 'busy' | 'past')]."""
    if not valid_date(day):
        return []
    d = date.fromisoformat(day)
    if d < date.today() or d > date.today() + timedelta(days=60):
        return []
    if str(d.weekday()) not in doctor["work_days"].split(","):
        return []
    taken = [
        r["time"] for r in db.query(
            "SELECT time FROM appointments WHERE doctor_id=? AND date=?"
            " AND status<>'cancelled' AND id<>?",
            (doctor["id"], day, exclude_id),
        )
    ]
    current = datetime.fromisoformat(f"{day}T{doctor['start_time']}")
    end = datetime.fromisoformat(f"{day}T{doctor['end_time']}")
    step = timedelta(minutes=doctor["slot_minutes"])
    slots = []
    while current + step <= end:
        value = current.strftime("%H:%M")
        # занято, если любая запись пересекается с этим интервалом
        busy = any(abs((datetime.fromisoformat(f"{day}T{t}") - current).total_seconds())
                   < step.total_seconds() for t in taken)
        state = "past" if current <= datetime.now() else "busy" if busy else "free"
        slots.append((value, state))
        current += step
    return slots


def free_slots(doctor, day: str, exclude_id: int = 0):
    return [t for t, state in slot_states(doctor, day, exclude_id) if state == "free"]


def nearest_slot(doctor):
    """Ближайшее свободное время: (дата, время) или None."""
    for day, _ in next_days(doctor):
        slots = free_slots(doctor, day)
        if slots:
            return day, slots[0]
    return None


def next_days(doctor, count=14):
    """Ближайшие рабочие дни врача."""
    result, d = [], date.today()
    for _ in range(61):
        if str(d.weekday()) in doctor["work_days"].split(","):
            result.append((d.isoformat(), f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"))
        if len(result) == count:
            break
        d += timedelta(days=1)
    return result


def parse_schedule(form):
    """Проверяет график из формы. Возвращает (значения, ошибка)."""
    days = ",".join(x for x in "0123456" if form.get(f"day{x}"))
    start, end = text(form, "start_time"), text(form, "end_time")
    minutes = text(form, "slot_minutes")
    if not days:
        return None, "Выберите хотя бы один рабочий день"
    if not (valid_time(start) and valid_time(end) and start < end):
        return None, "Проверьте время начала и окончания приёма"
    if minutes not in ("15", "20", "30", "45", "60"):
        return None, "Неверная длительность приёма"
    return (days, start, end, int(minutes)), None


def check_person(email, name, iin="", birth=""):
    """Проверка личных данных. Возвращает текст ошибки или None."""
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return "Введите корректный email"
    if len(name) < 3:
        return "Укажите ФИО"
    if iin and not re.fullmatch(r"\d{12}", iin):
        return "ИИН должен состоять из 12 цифр"
    if birth and not (valid_date(birth) and birth <= date.today().isoformat()):
        return "Проверьте дату рождения"
    return None
