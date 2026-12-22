# МедЦентр — запуск (Windows, терминал VS Code)

    python -m venv venv
    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    .\venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    python -m uvicorn app.main:app --reload

Сайт: http://127.0.0.1:8000

## Тестовые аккаунты
| Роль | Email | Пароль |
|---|---|---|
| Админ | admin@med.kz | admin123 |
| Пациент | patient@med.kz | patient123 |
| Врач (Терапевт) | ivanov@med.kz | doctor123 |
| Врач (Кардиолог) | petrova@med.kz | doctor123 |
| Врач (Невролог) | smirnov@med.kz | doctor123 |
| Врач (Педиатр) | nurlanova@med.kz | doctor123 |
| Врач (Хирург) | seitkali@med.kz | doctor123 |
| Врач (Офтальмолог) | kim@med.kz | doctor123 |
| Врач (Стоматолог) | omarov@med.kz | doctor123 |

Остальные врачи: abenova, kuznetsova, zhumabek, akhmetov, volkov, tulegen, sadykov (@med.kz, пароль doctor123).
Ещё пациенты: patient1@med.kz … patient4@med.kz, пароль patient123.

База: файл medcenter_v4.db (создаётся сам). Чтобы начать заново, остановите сервер и удалите его.
