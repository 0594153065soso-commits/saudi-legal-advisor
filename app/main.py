"""نقطة تشغيل الخادم. التوثيق التفاعلي للـ API متاح على /api/docs"""
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, analysis, db, files, seed, services_guide
from .config import settings
from .routers import admin, auth, cases, pilot, public, services
from .security import audit_in_background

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


def _purge_daily() -> None:
    while True:
        try:
            files.purge_expired()
        except Exception:  # noqa: BLE001 — تعثر يوم لا يوقف ما بعده
            log.exception("تعذر حذف الملفات المنتهية")
        time.sleep(24 * 3600)


class BodyLimit:
    """يرفض الطلب الأكبر من حده قبل معالجته، سواء أعلن حجمه أم لا."""
    JSON_BYTES, FILE_BYTES = 1024 * 1024, 26 * 1024 * 1024

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        limit = self.FILE_BYTES if path.startswith("/api/admin/") or path.endswith("/files") else self.JSON_BYTES
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        refuse = JSONResponse(status_code=413, content={"detail": "الطلب أكبر من الحد المسموح"})
        if declared.isdigit() and int(declared) > limit:
            return await refuse(scope, receive, send)
        body, size, more = [], 0, True
        if b"transfer-encoding" in dict(scope["headers"]):
            while more:
                part = await receive()
                if part["type"] != "http.request":
                    return
                body.append(part)
                size, more = size + len(part.get("body", b"")), part.get("more_body", False)
                if size > limit:
                    return await refuse(scope, receive, send)
        pending = iter(body)

        async def replay():
            return next(pending, None) or await receive()
        await self.app(scope, replay, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    seed.seed()
    services_guide.load()
    if settings.warm_up:
        threading.Thread(target=analysis.search_page, args=("فصل من العمل",), daemon=True).start()  # فهرسة المكتبة قبل أول سؤال
    if settings.env == "production":
        threading.Thread(target=_purge_daily, daemon=True).start()
    yield


app = FastAPI(title="المستشار القانوني الذكي السعودي — API", version=__version__, lifespan=lifespan,
              docs_url="/api/docs" if settings.api_docs else None, openapi_url="/api/openapi.json" if settings.api_docs else None, redoc_url=None)


app.add_middleware(BodyLimit)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(), camera=()"
    if settings.env == "production":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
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
    # قالب المسار ونوع الخطأ فقط: المسار نفسه قد يحمل رمز مشاركة، ونص الخطأ قد يحمل محتوى. في الخلفية: قاعدة مشغولة لا توقف الخادم
    audit_in_background("server.error", getattr(request.scope.get("route"), "path", "غير معروف"), type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "حدث خطأ غير متوقع. حاول مرة أخرى، وإن تكرر تواصل مع الدعم."})


app.include_router(auth.router)
app.include_router(public.router)
app.include_router(cases.router)
app.include_router(admin.router)
app.include_router(services.router)
app.include_router(pilot.router)


@app.get("/api/health")
def health():
    try:
        db.q1("SELECT 1 FROM domains LIMIT 1")
    except Exception:  # noqa: BLE001
        log.exception("قاعدة البيانات لا تستجيب")
        return JSONResponse(status_code=503, content={"ok": False, "detail": "قاعدة البيانات لا تستجيب"})
    return {"ok": True, "env": settings.env, "llm_provider": settings.llm_provider if settings.anthropic_api_key or settings.llm_provider == "extractive" else "extractive"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "غير موجود"})
    return FileResponse(STATIC / "index.html")
