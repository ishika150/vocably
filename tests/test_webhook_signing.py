import time

from app.webhooks import make_webhook_signature, verify_webhook_signature


def test_webhook_signature_verifies_body_and_rejects_tampering():
    secret = "vwhsec_test-only"
    timestamp = str(int(time.time()))
    body = b'{"id":"evt_1","type":"quiz.generated"}'
    header = make_webhook_signature(secret, timestamp, body)

    assert verify_webhook_signature(secret, header, body)
    assert not verify_webhook_signature(secret, header, body + b" ")
