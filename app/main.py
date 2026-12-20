"""FastAPI entry point."""
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import Settings, get_settings
from app.database import init_db
from app.deps import NotAuthenticated
from app.routers import admin, auth, public, queues, reports, tickets, tickets_api
from app.web import BASE_DIR, templates

settings = get_settings()
DEV_SECRET = Settings.model_fields["secret_key"].default


def check_secret(s: Settings) -> None:
    """Refuse to run outside development with the placeholder session secret."""
    if s.environment != "development" and s.secret_key == DEV_SECRET:
        raise RuntimeError("SECRET_KEY must be set to a long random value when ENVIRONMENT is not 'development'")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    check_secret(settings)
    init_db()  # create tables + seed defaults on startup (idempotent)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, session_cookie="helpdesk_session",
                   max_age=8 * 3600, same_site="lax", https_only=settings.environment != "development")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(public.router)
app.include_router(auth.router)
app.include_router(queues.router)
app.include_router(tickets.router)
app.include_router(admin.router)
app.include_router(reports.router)
app.include_router(tickets_api.router)


@app.exception_handler(NotAuthenticated)
async def to_login(request: Request, _exc: NotAuthenticated):
    return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)


@app.exception_handler(StarletteHTTPException)
async def friendly_403(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 403:
        return templates.TemplateResponse(request, "forbidden.html",
                                          {"user": None, "nav_queues": [], "active": ""}, status_code=403)
    return await http_exception_handler(request, exc)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}

