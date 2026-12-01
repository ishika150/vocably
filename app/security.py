import hashlib
import hmac
import secrets
from typing import Callable

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import APIKey
from app.ratelimit import API_LIMITER

API_SCOPES = (
    "vocabulary:write",
    "quiz:write",
    "sentence:write",
    "words:write",
    "webhooks:manage",
    "chat:write",
)


class ApiProblem(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}
        super().__init__(message)


def generate_api_key() -> str:
    return "vb_live_" + secrets.token_urlsafe(32)


def hash_api_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_api_key_token(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(token), stored_hash)


def hash_ip_address(ip_address: str) -> str:
    return hashlib.sha256(ip_address.encode("utf-8")).hexdigest()


def create_api_key(
    db: Session,
    name: str,
    scopes: list[str],
    *,
    created_by_id: str | None = None,
    creator_ip_hash: str | None = None,
    browser_owner_id: str | None = None,
) -> tuple[str, APIKey]:
    token = generate_api_key()
    record = APIKey(
        token_hash=hash_api_key(token),
        prefix=token[:20],
        name=name.strip() or "Vocably API key",
        scopes=list(scopes),
        created_by_id=created_by_id,
        creator_ip_hash=creator_ip_hash,
        browser_owner_id=browser_owner_id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return token, record


def client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def require_api_key(request: Request, db: Session = Depends(get_db)) -> APIKey:
    authorization = request.headers.get("authorization", "").strip()
    token = ""
    if authorization:
        scheme, separator, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and separator:
            token = value.strip()
    else:
        token = request.headers.get("x-api-key", "").strip()

    if not token.startswith("vb_live_"):
        raise ApiProblem(401, "invalid_api_key", "Provide a valid API key using Bearer auth or X-API-Key.")

    prefix = token[:20]
    candidates = db.scalars(
        select(APIKey).where(APIKey.prefix == prefix, APIKey.revoked_at.is_(None))
    ).all()
    record = next((item for item in candidates if verify_api_key_token(token, item.token_hash)), None)
    if record is None:
        raise ApiProblem(401, "invalid_api_key", "The API key is missing, invalid, or revoked.")

    allowed, retry_after = API_LIMITER.allow(f"api-key:{record.id}", 30, 60)
    if not allowed:
        raise ApiProblem(
            429,
            "rate_limit_exceeded",
            "This API key has reached its limit of 30 requests per minute. Please try again shortly.",
            {"Retry-After": str(retry_after)},
        )
    request.state.api_key = record
    return record


def require_scope(scope: str) -> Callable:
    def check_scope(key: APIKey = Depends(require_api_key)) -> APIKey:
        if scope not in (key.scopes or []):
            raise ApiProblem(403, "missing_scope", f"This key needs the '{scope}' scope for this action.")
        return key

    return check_scope
