from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import APIKey
from app.schemas import APIKeyCreateRequest, APIKeyCreated, APIKeyMetadata
from app.security import ApiProblem, create_api_key, require_api_key

router = APIRouter(prefix="/api/v1/keys", tags=["API keys"])


def key_metadata(record: APIKey) -> APIKeyMetadata:
    return APIKeyMetadata(
        id=record.id,
        prefix=record.prefix,
        name=record.name,
        scopes=record.scopes or [],
        created_at=record.created_at,
        revoked_at=record.revoked_at,
    )


@router.post(
    "",
    response_model=APIKeyCreated,
    status_code=201,
    summary="Create a child API key",
    description="Requires any valid API key. The new secret is returned once; only its SHA-256 hash is stored. The key creator can list and revoke it.",
    responses={401: {"description": "Missing or invalid API key"}, 422: {"description": "Invalid scope or name"}, 429: {"description": "Rate limit reached"}},
)
def create_key(
    payload: APIKeyCreateRequest,
    db: Session = Depends(get_db),
    current: APIKey = Depends(require_api_key),
) -> APIKeyCreated:
    token, record = create_api_key(
        db,
        payload.name,
        payload.scopes,
        created_by_id=current.id,
        browser_owner_id=current.browser_owner_id,
    )
    return APIKeyCreated(api_key=token, key=key_metadata(record))


@router.get(
    "",
    response_model=list[APIKeyMetadata],
    summary="List your API keys",
    description="Lists this key and keys it created. Secret values are never returned.",
    responses={401: {"description": "Missing or invalid API key"}, 429: {"description": "Rate limit reached"}},
)
def list_keys(db: Session = Depends(get_db), current: APIKey = Depends(require_api_key)) -> list[APIKeyMetadata]:
    records = db.scalars(
        select(APIKey)
        .where((APIKey.id == current.id) | (APIKey.created_by_id == current.id))
        .order_by(APIKey.created_at.desc())
    ).all()
    return [key_metadata(record) for record in records]


@router.delete(
    "/{key_id}",
    summary="Revoke an API key",
    description="Revokes this key or a child key created by it. Revoked keys cannot be used again.",
    responses={401: {"description": "Missing or invalid API key"}, 404: {"description": "Key not found"}, 429: {"description": "Rate limit reached"}},
)
def revoke_key(
    key_id: str,
    db: Session = Depends(get_db),
    current: APIKey = Depends(require_api_key),
) -> dict[str, str | bool]:
    record = db.scalar(select(APIKey).where(APIKey.id == key_id))
    if record is None or (record.id != current.id and record.created_by_id != current.id):
        raise ApiProblem(404, "key_not_found", "That API key was not found.")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": record.id, "revoked": True}
