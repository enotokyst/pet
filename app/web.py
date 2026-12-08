import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import User

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "app" / "templates"
UPLOAD_DIR = BASE_DIR / "uploads"
GENERATED_DIR = BASE_DIR / "generated"
MAX_UPLOAD_BYTES = 16 * 1024 * 1024

for folder in (UPLOAD_DIR, GENERATED_DIR):
    folder.mkdir(parents=True, exist_ok=True)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

IMAGE_SOURCE_LABELS = {
    "NONE": "не выбран",
    "BING": "Bing",
    "GENERATED": "генерация",
    "DOCX": "из DOCX",
}


def safe_filename(value: str, fallback: str = "file") -> str:
    name = Path(value or fallback).name
    name = re.sub(r"[^A-Za-zА-Яа-яЁё0-9._-]+", "_", name).strip("._")
    return name or fallback


def flash(request: Request, message: str, category: str = "success") -> None:
    flashes = request.session.setdefault("_flashes", [])
    flashes.append([category, message])
    request.session["_flashes"] = flashes[-10:]


def pop_flashes(request: Request) -> list[list[str]]:
    return request.session.pop("_flashes", [])


async def get_current_user(request: Request, db: AsyncSession) -> User | None:
    uid = request.session.get("user_id")
    if not uid:
        return None
    user = await db.get(User, int(uid))
    if not user or user.status in {"BLOCKED", "DELETED"} or not user.is_active:
        request.session.clear()
        return None
    return user


async def require_user(request: Request, db: AsyncSession) -> User:
    user = await get_current_user(request, db)
    if not user:
        flash(request, "Войдите в систему.", "warning")
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


async def require_admin(request: Request, db: AsyncSession) -> User:
    user = await require_user(request, db)
    if not user.is_admin():
        raise HTTPException(status_code=403, detail="Admin required")
    return user


def render(request: Request, template_name: str, *, current_user: User | None = None, **context: Any):
    context.update(
        request=request,
        current_user=current_user,
        flashes=pop_flashes(request),
        image_source_labels=IMAGE_SOURCE_LABELS,
        role_labels={"USER":"Пользователь", "PREMIUM":"Premium", "ADMIN":"Администратор", "SUPERADMIN":"Главный администратор"},
    )
    return templates.TemplateResponse(request, template_name, context)


def redirect(url: str, status_code: int = 303) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=status_code)
