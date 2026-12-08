import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from .database import AsyncSessionLocal, engine
from .bootstrap import ensure_admin_accounts
from .design_routes import router as designer_router
from .routes import router
from .web import BASE_DIR, render


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema preparation is an explicit deployment step, not a per-worker DDL operation.
    try:
        async with AsyncSessionLocal() as db:
            # Only one worker provisions missing administrators at a time.
            await db.execute(text("SELECT pg_advisory_xact_lock(763285103)"))
            await ensure_admin_accounts(db)
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="PresentAI",
    description="FastAPI backend for multi-user presentation generation",
    version="5.0.0",
    lifespan=lifespan,
)

secret_key = os.getenv("SESSION_SECRET", os.getenv("FLASK_SECRET_KEY", "dev-secret-change-me"))
app.add_middleware(
    SessionMiddleware,
    secret_key=secret_key,
    same_site="lax",
    https_only=os.getenv("COOKIE_HTTPS_ONLY", "0").lower() in {"1", "true", "yes"},
    max_age=int(os.getenv("SESSION_MAX_AGE", str(14 * 24 * 60 * 60))),
)
app.add_middleware(GZipMiddleware, minimum_size=1000)

cors_origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "").split(",") if item.strip()]
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
app.include_router(router)
app.include_router(designer_router)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    if exc.status_code == 401:
        return RedirectResponse(url=str(request.url_for("login")), status_code=303)
    if exc.status_code == 403:
        response = render(request, "error.html", current_user=None, code=403, message="Недостаточно прав для выполнения операции.")
        response.status_code = 403
        return response
    if exc.status_code == 404:
        response = render(request, "error.html", current_user=None, code=404, message="Страница или объект не найден.")
        response.status_code = 404
        return response
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
