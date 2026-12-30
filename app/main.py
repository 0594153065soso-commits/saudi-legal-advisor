"""نقطة تشغيل الخادم. التوثيق التفاعلي للـ API متاح على /api/docs"""
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, analysis, db, seed, services_guide
from .config import settings
from .routers import admin, auth, cases, public, services

STATIC = Path(__file__).resolve().parent.parent / "static"
log = logging.getLogger("sla")


class RedactSecretsFilter(logging.Filter):
    """يحجب رموز المشاركة وأي token في مسارات الطلبات قبل كتابتها في سجلات الوصول."""
    import re as _re
    _rx = _re.compile(r"(/api/shared/)[^\s/?\"]+|((?:token|code|key)=)[^&\s\"]+")

    def filter(self, record: logging.LogRecord) -> bool:
        def red(v):
            return self._rx.sub(lambda m: (m.group(1) or m.group(2)) + "[محجوب]", v) if isinstance(v, str) else v
        record.msg = red(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(red(a) for a in record.args)
        return True


for _name in ("uvicorn.access", "uvicorn.error", "sla"):
    logging.getLogger(_name).addFilter(RedactSecretsFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    seed.seed()
    services_guide.load()
    if settings.warm_up:
        threading.Thread(target=analysis.search_page, args=("فصل من العمل",), daemon=True).start()  # فهرسة المكتبة قبل أول سؤال
    yield


app = FastAPI(title="المستشار القانوني الذكي السعودي — API", version=__version__, lifespan=lifespan,
              docs_url="/api/docs" if settings.api_docs else None, openapi_url="/api/openapi.json", redoc_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(), camera=()"
    if not request.url.path.startswith("/api/docs"):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    # لا نسجل محتوى الطلب (قد يحتوي بيانات قضية حساسة)
    log.exception("خطأ غير متوقع في %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "حدث خطأ غير متوقع. حاول مرة أخرى، وإن تكرر تواصل مع الدعم."})


app.include_router(auth.router)
app.include_router(public.router)
app.include_router(cases.router)
app.include_router(admin.router)
app.include_router(services.router)


@app.get("/api/health")
def health():
    return {"ok": True, "env": settings.env, "llm_provider": settings.llm_provider if settings.anthropic_api_key or settings.llm_provider == "extractive" else "extractive"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "غير موجود"})
    return FileResponse(STATIC / "index.html")
