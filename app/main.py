from contextlib import asynccontextmanager
from pathlib import Path
import logging
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.utils import get_openapi
from fastapi.middleware.cors import CORSMiddleware

from app.database import Base, engine
from app import models  # noqa: F401 - registers every table before create_all
from app.routers import chat, decks, health, keys, quiz, sentence, ui, vocabulary, webhooks, words
from app.security import ApiProblem

logger = logging.getLogger("vocably")
APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Vocably API",
    version="1.0.0",
    description=(
        "Language learning and vocabulary practice assistant. Most /api/v1 routes require an API key "
        "in Authorization: Bearer or X-API-Key; /api/v1/languages and /health are public. "
        "Create a browser key at /developers. API keys are limited to 30 requests per minute; browser /ui routes "
        "are limited to 20 requests per minute per IP. Target and native languages must differ."
    ),
    docs_url="/docs",
    redoc_url=None,
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

# The extension requests the authenticated chat API directly. It receives permission
# only for its configured backend origin; no website/content-script origin is allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://[a-p]{32}$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)

app.include_router(health.router)
app.include_router(chat.router)
app.include_router(vocabulary.router)
app.include_router(quiz.router)
app.include_router(sentence.router)
app.include_router(words.router)
app.include_router(decks.router)
app.include_router(keys.router)
app.include_router(webhooks.router)
app.include_router(ui.router)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {}).update(
        {
            "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "Vocably API key"},
            "XAPIKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
        }
    )
    for path, methods in schema.get("paths", {}).items():
        if path.startswith("/api/v1/") and path != "/api/v1/languages":
            for operation in methods.values():
                if isinstance(operation, dict) and "responses" in operation:
                    operation["security"] = [{"BearerAuth": []}, {"XAPIKey": []}]
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


def _error_response(request: Request, status_code: int, code: str, message: str, headers=None):
    body = {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request.state, "request_id", "unknown"),
        }
    }
    return JSONResponse(status_code=status_code, content=body, headers=headers or {})


@app.exception_handler(ApiProblem)
async def handle_api_problem(request: Request, exc: ApiProblem):
    return _error_response(request, exc.status_code, exc.code, exc.message, exc.headers)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    message = "Please check the submitted values and try again."
    if errors:
        first = errors[0]
        raw = str(first.get("msg", ""))
        if raw.startswith("Value error, "):
            raw = raw[len("Value error, ") :]
        if "target_language and native_language must be different" in raw:
            message = "Choose different target and native languages."
        elif "supported language" in raw.lower() or "supported language code" in raw.lower():
            message = "Choose one of the ten supported languages."
        elif raw:
            message = raw[:240]
    return _error_response(request, 422, "invalid_request", message)


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/v1/"):
        message = exc.detail if isinstance(exc.detail, str) else "The requested resource was not found."
        code = {401: "unauthorized", 403: "forbidden", 404: "not_found", 429: "rate_limit_exceeded"}.get(exc.status_code, "request_failed")
        return _error_response(request, exc.status_code, code, message, exc.headers)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception):
    logger.exception("Unhandled Vocably error", exc_info=exc)
    if request.url.path.startswith("/api/v1/"):
        return _error_response(request, 500, "internal_error", "Vocably could not complete the request. Please try again.")
    return JSONResponse(status_code=500, content={"error": {"code": "internal_error", "message": "Something went wrong. Please try again."}})
