from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Webhook, WebhookDelivery
from app.schemas import (
    TestReceiverRequest,
    WebhookCreateRequest,
    WebhookCreated,
    WebhookDeliveryOut,
    WebhookSummary,
)
from app.security import ApiProblem, APIKey, require_scope
from app.webhooks import create_webhook_secret, validate_webhook_url

router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])


def webhook_summary(record: Webhook) -> WebhookSummary:
    return WebhookSummary(
        id=record.id,
        url=record.url,
        events=record.events or [],
        created_at=record.created_at,
        disabled_at=record.disabled_at,
    )


def create_webhook_record(
    db: Session,
    payload: WebhookCreateRequest,
    *,
    owner_type: str,
    owner_id: str,
) -> WebhookCreated:
    try:
        safe_url = validate_webhook_url(payload.url)
    except ValueError as exc:
        raise ApiProblem(422, "unsafe_webhook_url", str(exc)) from None
    secret = create_webhook_secret()
    record = Webhook(
        owner_type=owner_type,
        owner_id=owner_id,
        url=safe_url,
        secret=secret,
        events=payload.events,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return WebhookCreated(**webhook_summary(record).model_dump(), secret=secret)


def find_owned_webhook(db: Session, webhook_id: str, key: APIKey) -> Webhook:
    record = db.scalar(
        select(Webhook).where(
            Webhook.id == webhook_id,
            Webhook.owner_type == "api_key",
            Webhook.owner_id == key.id,
        )
    )
    if record is None:
        raise ApiProblem(404, "webhook_not_found", "That webhook was not found.")
    return record


@router.get(
    "",
    response_model=list[WebhookSummary],
    summary="List webhooks",
    description="Lists webhook endpoints for this API key without revealing their signing secrets. Requires webhooks:manage.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 429: {"description": "Rate limit reached"}},
)
def list_webhooks(db: Session = Depends(get_db), key: APIKey = Depends(require_scope("webhooks:manage"))) -> list[WebhookSummary]:
    records = db.scalars(
        select(Webhook)
        .where(Webhook.owner_type == "api_key", Webhook.owner_id == key.id, Webhook.disabled_at.is_(None))
        .order_by(Webhook.created_at.desc())
    ).all()
    return [webhook_summary(record) for record in records]


@router.post(
    "",
    response_model=WebhookCreated,
    status_code=201,
    summary="Register a webhook",
    description="Registers an HTTPS public endpoint and returns its signing secret once. Private and localhost destinations are blocked. Requires webhooks:manage.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid or unsafe webhook URL"}, 429: {"description": "Rate limit reached"}},
)
def create_webhook(
    payload: WebhookCreateRequest,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("webhooks:manage")),
) -> WebhookCreated:
    return create_webhook_record(db, payload, owner_type="api_key", owner_id=key.id)


@router.post(
    "/test-receiver",
    summary="Built-in webhook test receiver",
    description="Accepts a sample event for integration checks and reports its event type and whether a signature header was supplied. Requires webhooks:manage.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid event body"}, 429: {"description": "Rate limit reached"}},
)
def test_receiver(
    payload: TestReceiverRequest = Body(..., examples={"sample": {"value": {"id": "evt_demo", "type": "vocabulary.generated", "created_at": "2026-01-01T00:00:00Z", "data": {"items": []}}}}),
    signature: str | None = Header(default=None, alias="X-Vocably-Signature"),
    key: APIKey = Depends(require_scope("webhooks:manage")),
) -> dict[str, object]:
    # This endpoint is a safe echo target for clients testing their receiver integration.
    return {
        "received": True,
        "event_id": payload.id,
        "event_type": payload.type,
        "signature_header_present": bool(signature),
        "message": "Vocably received the sample event.",
    }


@router.delete(
    "/{webhook_id}",
    summary="Disable a webhook",
    description="Stops future deliveries to this endpoint. Requires webhooks:manage.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 404: {"description": "Webhook not found"}, 429: {"description": "Rate limit reached"}},
)
def delete_webhook(
    webhook_id: str,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("webhooks:manage")),
) -> dict[str, str | bool]:
    record = find_owned_webhook(db, webhook_id, key)
    if record.disabled_at is None:
        record.disabled_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": record.id, "disabled": True}


@router.get(
    "/{webhook_id}/deliveries",
    response_model=list[WebhookDeliveryOut],
    summary="List webhook delivery attempts",
    description="Returns recent attempts for this webhook, including each retry. Requires webhooks:manage.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 404: {"description": "Webhook not found"}, 429: {"description": "Rate limit reached"}},
)
def list_deliveries(
    webhook_id: str,
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("webhooks:manage")),
) -> list[WebhookDeliveryOut]:
    record = find_owned_webhook(db, webhook_id, key)
    deliveries = db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.webhook_id == record.id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(limit)
    ).all()
    return [
        WebhookDeliveryOut(
            id=item.id,
            event_id=item.event_id,
            event_type=item.event_type,
            attempt=item.attempt,
            http_status=item.http_status,
            success=item.success,
            response_excerpt=item.response_excerpt,
            created_at=item.created_at,
        )
        for item in deliveries
    ]
