"""База данных SQLite: таблицы и тестовые данные."""
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .security import hash_password

DB_PATH = Path(__file__).resolve().parent.parent / "medcenter_v4.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('patient','doctor','admin')),
    full_name     TEXT NOT NULL,
    phone         TEXT NOT NULL DEFAULT '',
    iin           TEXT NOT NULL DEFAULT '',
    birth_date    TEXT NOT NULL DEFAULT '',
    is_active     INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_iin ON users(iin) WHERE iin <> '';

CREATE TABLE IF NOT EXISTS departments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    floor       INTEGER NOT NULL,
    image       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS patient_info (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    address     TEXT NOT NULL DEFAULT '',
    clinic      TEXT NOT NULL DEFAULT '',
    blood_group TEXT NOT NULL DEFAULT '',
    allergies   TEXT NOT NULL DEFAULT '',
    insurance   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS records (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    author_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('analysis','prescription','certificate','sick_leave')),
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    date       TEXT NOT NULL,
    valid_to   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS tickets (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    status  TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','closed'))
);

CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    author_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    link       TEXT NOT NULL DEFAULT '',
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS reviews (
    appointment_id INTEGER PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
    rating         INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment        TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS doctors (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    specialization TEXT NOT NULL,
    department_id  INTEGER REFERENCES departments(id),
    education      TEXT NOT NULL DEFAULT '',
    position       TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT '',
    degree         TEXT NOT NULL DEFAULT '',
    residency      TEXT NOT NULL DEFAULT '',
    courses        TEXT NOT NULL DEFAULT '',
    languages      TEXT NOT NULL DEFAULT '',
    services       TEXT NOT NULL DEFAULT '',
    career         TEXT NOT NULL DEFAULT '',
    photo          TEXT NOT NULL DEFAULT 'default.svg',
    cabinet        TEXT NOT NULL DEFAULT '',
    experience     INTEGER NOT NULL DEFAULT 0,
    about          TEXT NOT NULL DEFAULT '',
    work_days      TEXT NOT NULL DEFAULT '0,1,2,3,4',
    start_time     TEXT NOT NULL DEFAULT '09:00',
    end_time       TEXT NOT NULL DEFAULT '17:00',
    slot_minutes   INTEGER NOT NULL DEFAULT 30
);

CREATE TABLE IF NOT EXISTS appointments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    doctor_id  INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
    date       TEXT NOT NULL,
    time       TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'booked'
               CHECK (status IN ('booked','confirmed','completed','cancelled','no_show')),
    reason     TEXT NOT NULL DEFAULT '',
    diagnosis  TEXT NOT NULL DEFAULT '',
    treatment  TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
-- Одно время у врача и у пациента нельзя занять дважды
CREATE UNIQUE INDEX IF NOT EXISTS ux_doctor_slot
    ON appointments(doctor_id, date, time) WHERE status <> 'cancelled';
CREATE UNIQUE INDEX IF NOT EXISTS ux_patient_slot
    ON appointments(patient_id, date, time) WHERE status <> 'cancelled';

CREATE TRIGGER IF NOT EXISTS n_new AFTER INSERT ON appointments BEGIN
    INSERT INTO notifications(user_id,text,link) VALUES (NEW.patient_id, 'Новая запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/patient');
    INSERT INTO notifications(user_id,text,link) SELECT user_id, 'Новая запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/doctor/appointments/' || NEW.id FROM doctors WHERE id=NEW.doctor_id;
    INSERT INTO notifications(user_id,text,link) SELECT id, 'Новая запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/admin/appointments/' || NEW.id FROM users WHERE role='admin';
END;
CREATE TRIGGER IF NOT EXISTS n_status AFTER UPDATE ON appointments WHEN OLD.status<>NEW.status AND OLD.date=NEW.date AND OLD.time=NEW.time BEGIN
    INSERT INTO notifications(user_id,text,link) VALUES (NEW.patient_id, 'Запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time||': статус «'||CASE NEW.status WHEN 'booked' THEN 'Ожидает' WHEN 'confirmed' THEN 'Подтверждена' WHEN 'completed' THEN 'Завершена' WHEN 'cancelled' THEN 'Отменена' ELSE 'Неявка' END||'»', '/patient');
    INSERT INTO notifications(user_id,text,link) SELECT user_id, 'Запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time||': статус «'||CASE NEW.status WHEN 'booked' THEN 'Ожидает' WHEN 'confirmed' THEN 'Подтверждена' WHEN 'completed' THEN 'Завершена' WHEN 'cancelled' THEN 'Отменена' ELSE 'Неявка' END||'»', '/doctor/appointments/' || NEW.id FROM doctors WHERE id=NEW.doctor_id;
    INSERT INTO notifications(user_id,text,link) SELECT id, 'Запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time||': статус «'||CASE NEW.status WHEN 'booked' THEN 'Ожидает' WHEN 'confirmed' THEN 'Подтверждена' WHEN 'completed' THEN 'Завершена' WHEN 'cancelled' THEN 'Отменена' ELSE 'Неявка' END||'»', '/admin/appointments/' || NEW.id FROM users WHERE role='admin';
END;
CREATE TRIGGER IF NOT EXISTS n_move AFTER UPDATE ON appointments WHEN OLD.date<>NEW.date OR OLD.time<>NEW.time BEGIN
    INSERT INTO notifications(user_id,text,link) VALUES (NEW.patient_id, 'Перенесена запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/patient');
    INSERT INTO notifications(user_id,text,link) SELECT user_id, 'Перенесена запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/doctor/appointments/' || NEW.id FROM doctors WHERE id=NEW.doctor_id;
    INSERT INTO notifications(user_id,text,link) SELECT id, 'Перенесена запись'||' №' || NEW.id || ' на ' || strftime('%d.%m.%Y', NEW.date) || ' ' || NEW.time, '/admin/appointments/' || NEW.id FROM users WHERE role='admin';
END;
CREATE TRIGGER IF NOT EXISTS n_record AFTER INSERT ON records BEGIN
    INSERT INTO notifications(user_id,text,link) VALUES (NEW.patient_id, 'Новый документ: ' || NEW.title, '/patient/data');
END;
CREATE TRIGGER IF NOT EXISTS n_message AFTER INSERT ON messages BEGIN
    INSERT INTO notifications(user_id,text,link)
      SELECT u.id, 'Поддержка, обращение №' || t.id || ': новое сообщение', '/support/' || t.id
      FROM tickets t JOIN users u ON (u.role='admin' OR u.id=t.user_id)
      WHERE t.id=NEW.ticket_id AND u.id<>NEW.author_id;
END;
CREATE TRIGGER IF NOT EXISTS n_schedule AFTER UPDATE OF work_days,start_time,end_time,slot_minutes ON doctors
WHEN OLD.work_days<>NEW.work_days OR OLD.start_time<>NEW.start_time OR OLD.end_time<>NEW.end_time OR OLD.slot_minutes<>NEW.slot_minutes BEGIN
    INSERT INTO notifications(user_id,text,link)
      SELECT id, 'Изменён график врача: ' || (SELECT full_name FROM users WHERE id=NEW.user_id), '/doctors/' || NEW.id
      FROM users WHERE role='admin' OR id=NEW.user_id
        OR id IN (SELECT patient_id FROM appointments WHERE doctor_id=NEW.id AND status IN ('booked','confirmed'));
END;
"""


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:  # commit при успехе, rollback при ошибке
            yield con
    finally:
        con.close()


def query(sql, args=()):
    with connect() as con:
        return con.execute(sql, args).fetchall()


def one(sql, args=()):
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql, args=()):
    with connect() as con:
        return con.execute(sql, args).lastrowid


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)
        if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return

        def user(email, password, role, name, phone="", iin="", birth=""):
            return con.execute(
                "INSERT INTO users(email,password_hash,role,full_name,phone,iin,birth_date)"
                " VALUES (?,?,?,?,?,?,?)",
                (email, hash_password(password), role, name, phone, iin, birth),
            ).lastrowid

        user("admin@med.kz", "admin123", "admin", "Администратор")
        patient = user("patient@med.kz", "patient123", "patient", "Ахметов Данияр Серикович",
                       "+7 701 000 00 00", "000000000001", "2000-05-14")
        departments = [
            ("Терапия", "Первичный приём, обследование и направление к узким специалистам.", 1, "therapy.svg"),
            ("Кардиология", "Диагностика и лечение заболеваний сердца и сосудов.", 2, "cardio.svg"),
            ("Неврология", "Головные боли, нарушения сна, заболевания нервной системы.", 3, "neuro.svg"),
            ("Педиатрия", "Наблюдение и лечение детей с рождения до 18 лет.", 1, "pediatric.svg"),
            ("Хирургия", "Консультации хирурга и травматолога, перевязки.", 2, "surgery.svg"),
            ("Офтальмология", "Проверка зрения, подбор очков, лечение глаз.", 3, "eye.svg"),
            ("Стоматология", "Лечение и профилактика заболеваний зубов и дёсен.", 4, "dental.svg"),
        ]
        dep = {}
        for row in departments:
            dep[row[0]] = con.execute(
                "INSERT INTO departments(name,description,floor,image) VALUES (?,?,?,?)", row).lastrowid

        # email, ФИО, отделение, специальность, кабинет, стаж, дни, начало, конец, минут
        doctors = [
            ("ivanov", "Иванов Иван Иванович", "Терапия", "Терапевт", "101", 12, "0,1,2,3,4", "09:00", "17:00", 30),
            ("petrova", "Петрова Анна Сергеевна", "Кардиология", "Кардиолог", "205", 9, "0,2,4", "10:00", "18:00", 30),
            ("smirnov", "Смирнов Алексей Павлович", "Неврология", "Невролог", "310", 15, "1,3,5", "08:00", "14:00", 30),
            ("nurlanova", "Нурланова Айгерим Маратовна", "Педиатрия", "Педиатр", "110", 8, "0,1,2,3,4,5", "08:00", "13:00", 20),
            ("seitkali", "Сейткали Ерлан Болатович", "Хирургия", "Хирург", "215", 18, "0,1,3", "09:00", "15:00", 45),
            ("kim", "Ким Виктория Олеговна", "Офтальмология", "Офтальмолог", "305", 7, "1,2,3,4,5", "11:00", "19:00", 20),
            ("omarov", "Омаров Тимур Асхатович", "Стоматология", "Стоматолог-терапевт", "401", 10, "0,1,2,3,4", "10:00", "19:00", 60),
            ("abenova", "Абенова Динара Кайратовна", "Терапия", "Терапевт", "102", 6, "1,2,3,4,5", "12:00", "20:00", 30),
            ("kuznetsova", "Кузнецова Мария Игоревна", "Кардиология", "Кардиолог-аритмолог", "206", 14, "1,3", "09:00", "16:00", 45),
            ("zhumabek", "Жумабекова Асель Нурлановна", "Неврология", "Невролог", "311", 11, "0,2,4,5", "13:00", "18:00", 30),
            ("akhmetov", "Ахметов Руслан Даулетович", "Педиатрия", "Педиатр", "111", 5, "0,1,2,3,4", "14:00", "19:00", 20),
            ("volkov", "Волков Дмитрий Андреевич", "Хирургия", "Травматолог-ортопед", "216", 13, "2,4,5", "09:00", "17:00", 30),
            ("tulegen", "Тулегенова Жанна Ериковна", "Стоматология", "Стоматолог-ортодонт", "402", 9, "1,3,5", "09:00", "15:00", 30),
            ("sadykov", "Садыков Арман Талгатович", "Офтальмология", "Офтальмолог", "306", 16, "0,2,4", "08:00", "14:00", 30),
        ]
        ids = []
        for n, (login, name, d, spec, cab, exp, days, start, end, minutes) in enumerate(doctors, 1):
            uid = user(f"{login}@med.kz", "doctor123", "doctor", name)
            ids.append(con.execute(
                "INSERT INTO doctors(user_id,specialization,department_id,cabinet,experience,about,"
                "education,photo,work_days,start_time,end_time,slot_minutes)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, spec, dep[d], cab, exp,
                 f"{spec}, отделение «{d}». Консультации, диагностика и наблюдение пациентов.",
                 "Медицинский университет (демонстрационные данные)", f"{n}.svg",
                 days, start, end, minutes)).lastrowid)

        # Демо-занятость: часть времени у каждого врача уже занята другими пациентами
        names = ["Сапаров Нурсултан", "Литвинова Ольга", "Бекенов Адиль", "Муратова Камила"]
        others = [user(f"patient{i}@med.kz", "patient123", "patient", name, iin=f"{i + 1:012d}")
                  for i, name in enumerate(names, 1)]
        for number, doctor_id in enumerate(ids):
            days, start, end, minutes = doctors[number][6:]
            for offset in range(14):
                day = date.today() + timedelta(days=offset)
                if str(day.weekday()) not in days.split(","):
                    continue
                current = datetime.fromisoformat(f"{day}T{start}")
                stop = datetime.fromisoformat(f"{day}T{end}")
                index = 0
                while current + timedelta(minutes=minutes) <= stop:
                    if (index + number + offset) % 3 == 0:
                        con.execute(
                            "INSERT OR IGNORE INTO appointments(patient_id,doctor_id,date,time,reason)"
                            " VALUES (?,?,?,?,?)",
                            (others[(index + number) % 4], doctor_id, day.isoformat(),
                             current.strftime("%H:%M"), "Консультация"))
                    current += timedelta(minutes=minutes)
                    index += 1

        past = (date.today() - timedelta(days=7)).isoformat()
        con.execute(
            "INSERT INTO appointments(patient_id,doctor_id,date,time,status,reason,diagnosis,treatment)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (patient, ids[0], past, "10:00", "completed", "Кашель, температура",
             "ОРВИ (тестовая запись)", "Покой, обильное питьё, повторный осмотр при ухудшении."),
        )

        # Подробные профили врачей (демонстрационные, вымышленные данные)
        services = {
            "Терапия": "Первичный приём; расшифровка анализов; диспансерное наблюдение",
            "Кардиология": "Консультация; ЭКГ; суточное мониторирование давления",
            "Неврология": "Консультация; неврологический осмотр; лечение головных болей",
            "Педиатрия": "Осмотр ребёнка; контроль развития; консультация по прививкам",
            "Хирургия": "Консультация; перевязки; лечение травм",
            "Офтальмология": "Проверка зрения; подбор очков; измерение внутриглазного давления",
            "Стоматология": "Осмотр; лечение кариеса; профессиональная гигиена",
        }
        rows = con.execute("SELECT d.id, d.experience, d.specialization, dp.name FROM doctors d"
                           " JOIN departments dp ON dp.id=d.department_id").fetchall()
        heads = set()
        for doctor_id, exp, spec, dname in sorted(rows, key=lambda r: -r[1]):
            head = dname not in heads
            heads.add(dname)
            start = date.today().year - exp
            category = "Высшая" if exp >= 12 else "Первая" if exp >= 8 else "Вторая"
            con.execute(
                "UPDATE doctors SET position=?,category=?,degree=?,education=?,residency=?,courses=?,"
                "languages=?,services=?,career=?,about=? WHERE id=?",
                (f"Заведующий отделением «{dname}»" if head else f"Врач: {spec.lower()}",
                 category,
                 "Кандидат медицинских наук" if exp >= 15 else "Без учёной степени",
                 f"Учебный медицинский университет, лечебное дело, {start - 8}–{start - 2} (демо)",
                 f"Резидентура по направлению «{dname}», {start - 2}–{start}",
                 f"Повышение квалификации по направлению «{dname}», {date.today().year - 1}",
                 "Казахский, русский, английский" if doctor_id % 3 == 0 else "Казахский, русский",
                 services[dname],
                 f"{start}–{start + exp // 2}: городская поликлиника (демо)\n{start + exp // 2} — н. в.: МедЦентр",
                 f"{spec} со стажем {exp} лет. Ведёт приём в отделении «{dname}».",
                 doctor_id))

        con.execute("INSERT INTO patient_info VALUES (?,?,?,?,?,?)",
                    (patient, "г. Примерный, ул. Учебная, д. 1, кв. 1 (демо)",
                     "Поликлиника №1, участок 3 (демо)", "A(II) Rh+", "Пенициллин", "Застрахован (ОСМС), демо"))
        author = con.execute("SELECT user_id FROM doctors WHERE id=?", (ids[0],)).fetchone()[0]
        for kind, title, content, valid in [
            ("analysis", "Общий анализ крови", "Гемоглобин: 142 г/л (норма 130–170)\nЛейкоциты: 6,1 (норма 4–9)\nСОЭ: 8 мм/ч (норма 2–15)", ""),
            ("analysis", "Анализ на глюкозу", "Глюкоза: 5,0 ммоль/л (норма 3,9–6,1)", ""),
            ("prescription", "Рецепт: парацетамол", "Парацетамол 500 мг, по назначению врача при температуре.", (date.today() + timedelta(days=30)).isoformat()),
            ("certificate", "Справка о посещении врача", "Пациент был на приёме у терапевта.", ""),
            ("sick_leave", "Больничный лист", "Освобождение от работы по причине ОРВИ, 3 дня.", (date.today() - timedelta(days=4)).isoformat()),
        ]:
            con.execute("INSERT INTO records(patient_id,author_id,kind,title,content,date,valid_to)"
                        " VALUES (?,?,?,?,?,?,?)", (patient, author, kind, title, content, past, valid))

        # после заполнения демо-базы оставляем по одному приветственному уведомлению
        con.execute("DELETE FROM notifications")
        con.execute("INSERT INTO notifications(user_id,text) SELECT id, 'Добро пожаловать в МедЦентр!' FROM users")
