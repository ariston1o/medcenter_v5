"""Точка входа: python -m uvicorn app.main:app --reload"""
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import admin, api, db, doctor, extra, patient, public
from .common import BASE, render

db.init_db()

# Секретный ключ сессий создаётся один раз и хранится в файле
key_file = BASE.parent / ".secret_key"
if not key_file.exists():
    key_file.write_text(secrets.token_hex(32))

app = FastAPI(title="Система онлайн-записи в медицинский центр", version="2.0.0")
app.add_middleware(SessionMiddleware, secret_key=key_file.read_text(), max_age=60 * 60 * 8)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

for module in (public, patient, doctor, admin, extra):
    app.include_router(module.router, include_in_schema=False)
app.include_router(api.router)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    response = render(request, "error.html", code=exc.status_code, message=exc.detail)
    response.status_code = exc.status_code
    return response
