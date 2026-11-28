import pytest

from app.webhooks import validate_webhook_url


def test_webhook_ssrf_guard_rejects_plain_http_and_private_destinations():
    with pytest.raises(ValueError, match="HTTPS"):
        validate_webhook_url("http://example.com/events")
    with pytest.raises(ValueError, match="localhost"):
        validate_webhook_url("https://localhost/events")
    with pytest.raises(ValueError, match="private"):
        validate_webhook_url("https://10.1.2.3/events")
