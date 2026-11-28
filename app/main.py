"""FastAPI application: wiring, logging, error handling, /health, static UI."""
import logging
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import BASE_DIR, settings
from app.db import engine, init_db
from app.errors import ApiError
from app.routes import auth, pos

# ---- logging: one line per event, with timestamp, to stdout (Render's log viewer) ----
logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S%z",
    force=True,
)
log = logging.getLogger("app")

@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


def _startup() -> None:
    try:
        init_db()
        from scripts.seed import seed_users_from_env

        seed_users_from_env()
    except Exception:
        # Keep the process up so /health can report the problem instead of a crash loop.
        log.exception("startup: database initialisation failed")
    try:
        from app.storage import get_storage

        get_storage().ensure_bucket()
    except Exception:
        log.exception("startup: storage check failed")
    if settings.secret_key_generated:
        log.warning("SECRET_KEY is not set: using a random key for this process; logins reset on restart")
    if settings.env == "production" and settings.storage_backend != "supabase":
        log.error("STORAGE_BACKEND is %r in production: PDFs would be lost on restart", settings.storage_backend)
    log.info("startup complete env=%s storage=%s ocr=%s", settings.env, settings.storage_backend, settings.ocr_enabled)


app = FastAPI(title="PEP Brands PO Desk", docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json", lifespan=lifespan)


# ---- request log + catch-all error handler ----
@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    request.state.rid = rid
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Full traceback goes to the logs; the user gets a short message + reference.
        log.exception("unhandled error rid=%s %s %s", rid, request.method, request.url.path)
        response = JSONResponse(
            status_code=500,
            content={"error": {"code": "server_error",
                               "message": f"Something went wrong on our side. Please try again. "
                                          f"If it keeps happening, quote reference {rid}.",
                               "reference": rid}},
        )
    ms = (time.perf_counter() - start) * 1000
    if request.url.path != "/health" or response.status_code != 200:
        log.info("%s %s -> %s %.0fms user=%s rid=%s", request.method, request.url.path, response.status_code, ms,
                 getattr(request.state, "user", "-"), rid)
    response.headers["X-Request-ID"] = rid
    return response


@app.exception_handler(ApiError)
async def _api_error(request: Request, exc: ApiError):
    if exc.status >= 500:
        log.error("api error %s: %s rid=%s", exc.code, exc.message, getattr(request.state, "rid", "-"))
    return JSONResponse(status_code=exc.status, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    fields = []
    for e in exc.errors():
        loc = [str(p) for p in e.get("loc", []) if p not in ("body", "query", "path")]
        fields.append({"field": ".".join(loc), "code": "invalid", "message": e.get("msg", "Invalid value")})
    return JSONResponse(status_code=422, content={"error": {
        "code": "invalid_input", "message": "Some values are missing or invalid.", "fields": fields}})


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    msg = "Not found." if exc.status_code == 404 else str(exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": "http_error", "message": msg}})


# ---- health ----
@app.get("/health")
def health(deep: bool = False):
    """200 only when the app is up AND the database answers. 503 otherwise.
    ?deep=1 also checks the storage bucket."""
    body = {"status": "ok", "database": "ok", "time": datetime.now(timezone.utc).isoformat()}
    status = 200
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        log.error("health: database unreachable: %s", exc.__class__.__name__)
        body.update(status="error", database="unreachable")
        status = 503
    if deep:
        try:
            from app.storage import get_storage

            body["storage_backend"] = settings.storage_backend
            if settings.env == "production" and settings.storage_backend != "supabase":
                # Files on a hosted server's disk vanish on restart: report it as a failure.
                log.error("health: production is storing PDFs on local disk; set STORAGE_BACKEND=supabase")
                ok = False
            else:
                ok = get_storage().check()
            body["storage"] = "ok" if ok else "unreachable"
        except Exception as exc:
            log.error("health: storage check failed: %s", exc.__class__.__name__)
            body["storage"] = "unreachable"
        if body["storage"] != "ok":
            body["status"], status = "error", 503
    return JSONResponse(status_code=status, content=body)


app.include_router(auth.router)
app.include_router(pos.router)

STATIC = BASE_DIR / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
