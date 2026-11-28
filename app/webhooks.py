import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Webhook, WebhookDelivery


def validate_webhook_url(url: str) -> str:
    """Require HTTPS and reject literal or DNS-resolved private destinations."""
    try:
        parsed = urlsplit(url.strip())
        hostname = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port or 443
    except ValueError as exc:
        raise ValueError("Enter a valid HTTPS webhook URL.") from exc

    if parsed.scheme.lower() != "https" or not hostname or parsed.username or parsed.password:
        raise ValueError("Webhook URLs must use HTTPS and cannot contain credentials.")
    if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Webhook URLs cannot point to localhost or a private host.")
    if not 1 <= port <= 65535:
        raise ValueError("Enter a valid HTTPS port.")

    addresses: set[str] = set()
    try:
        addresses.add(str(ipaddress.ip_address(hostname)))
    except ValueError:
        try:
            results = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("Webhook host could not be resolved to a public address.") from exc
        for result in results:
            try:
                addresses.add(str(ipaddress.ip_address(result[4][0])))
            except (ValueError, IndexError):
                continue

    if not addresses:
        raise ValueError("Webhook host did not resolve to a public address.")
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Webhook URLs cannot resolve to private, local, or reserved addresses.")
    return url.strip()


def make_webhook_signature(secret: str, timestamp: str, body: bytes) -> str:
    signed = timestamp.encode("utf-8") + b"." + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_webhook_signature(
    secret: str,
    header: str,
    body: bytes,
    *,
    now: int | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    try:
        values = dict(part.strip().split("=", 1) for part in header.split(","))
        timestamp = values["t"]
        supplied = values["v1"]
        numeric_timestamp = int(timestamp)
    except (ValueError, KeyError):
        return False
    current = int(time.time()) if now is None else now
    if abs(current - numeric_timestamp) > tolerance_seconds:
        return False
    expected_header = make_webhook_signature(secret, timestamp, body)
    expected = expected_header.split("v1=", 1)[1]
    return hmac.compare_digest(expected, supplied)


def create_webhook_secret() -> str:
    return "vwhsec_" + secrets.token_urlsafe(32)


def _event_payload(event_type: str, data: dict) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "type": event_type,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }


def queue_webhook_event(
    background_tasks: BackgroundTasks,
    *,
    owner_type: str,
    owner_id: str,
    event_type: str,
    data: dict,
) -> None:
    payload = _event_payload(event_type, data)
    background_tasks.add_task(deliver_webhook_event, owner_type, owner_id, payload)


def queue_api_key_event(
    background_tasks: BackgroundTasks,
    *,
    key,
    event_type: str,
    data: dict,
) -> None:
    """Fan API events out to API-registered hooks and the creator's developer-page hooks."""
    payload = _event_payload(event_type, data)
    background_tasks.add_task(deliver_webhook_event, "api_key", key.id, payload)
    if key.browser_owner_id:
        background_tasks.add_task(deliver_webhook_event, "browser", key.browser_owner_id, payload)


def deliver_webhook_event(owner_type: str, owner_id: str, payload: dict) -> None:
    """Deliver an event to matching hooks; persist every attempt for debugging."""
    event_type = payload.get("type", "unknown")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with SessionLocal() as db:
        hooks = db.scalars(
            select(Webhook).where(
                Webhook.owner_type == owner_type,
                Webhook.owner_id == owner_id,
                Webhook.disabled_at.is_(None),
            )
        ).all()
        for hook in hooks:
            if event_type not in (hook.events or []):
                continue
            for attempt in range(1, 4):
                if attempt > 1:
                    time.sleep(0.25 * (attempt - 1))
                status_code = None
                success = False
                excerpt = None
                try:
                    validate_webhook_url(hook.url)
                    timestamp = str(int(time.time()))
                    signature = make_webhook_signature(hook.secret, timestamp, body)
                    response = httpx.post(
                        hook.url,
                        content=body,
                        headers={
                            "Content-Type": "application/json",
                            "User-Agent": "Vocably-Webhooks/1.0",
                            "X-Vocably-Signature": signature,
                        },
                        timeout=5.0,
                        follow_redirects=False,
                    )
                    status_code = response.status_code
                    success = 200 <= response.status_code < 300
                    excerpt = response.text[:500]
                except Exception as exc:
                    # Never persist URLs, secrets, or arbitrary exception text in the log.
                    excerpt = f"Delivery failed ({type(exc).__name__})."

                db.add(
                    WebhookDelivery(
                        webhook_id=hook.id,
                        event_id=str(payload.get("id", "")),
                        event_type=event_type,
                        attempt=attempt,
                        http_status=status_code,
                        success=success,
                        response_excerpt=excerpt,
                    )
                )
                db.commit()
                if success:
                    break
