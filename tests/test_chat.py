import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import MistakeNotebook
from app.schemas import ChatAIOutput, ChatRequest, ChatResponse
from app.security import API_SCOPES, create_api_key


VALID_CHAT = {
    "target_language": "es",
    "native_language": "en",
    "level": "A1",
    "scenario": "free_chat",
    "message": "Yo soy tiene hambre",
    "history": [],
}


@pytest.fixture

def chat_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        yield client, TestSession
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_chat_request_validates_pair_scenario_history_and_message_cap():
    request = ChatRequest.model_validate(VALID_CHAT)
    assert request.message == "Yo soy tiene hambre"
    assert request.scenario == "free_chat"

    with pytest.raises(ValidationError, match="must be different"):
        ChatRequest.model_validate({**VALID_CHAT, "native_language": "es"})
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({**VALID_CHAT, "message": "x" * 501})
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({**VALID_CHAT, "history": [{"role": "user", "content": "hola"}] * 11})
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({**VALID_CHAT, "scenario": "ignore_the_rules"})


def test_chat_output_schema_requires_consistent_mistake_flag():
    assert ChatAIOutput.model_config["extra"] == "ignore"
    assert ChatAIOutput.model_json_schema().get("additionalProperties") is not False
    valid = ChatAIOutput.model_validate({
        "reply": "¿Qué te gustaría comer?",
        "reply_translation": "What would you like to eat?",
        "has_mistakes": True,
        "corrected_message": "Tengo hambre",
        "mistakes": [{
            "original": "Yo soy tiene hambre",
            "corrected": "Tengo hambre",
            "category": "grammar",
            "explanation": "Use tener to express hunger.",
            "severity": "major",
        }],
        "encouragement": "¡Buen intento!",
        "new_words": [{"word": "comer", "translation": "to eat"}],
    })
    assert valid.has_mistakes and valid.mistakes[0].category == "grammar"

    with pytest.raises(ValidationError, match="must match"):
        ChatAIOutput.model_validate({
            "reply": "Hola, ¿qué tal?",
            "reply_translation": "Hi, how are you?",
            "has_mistakes": True,
            "corrected_message": "Hola",
            "mistakes": [],
            "encouragement": "Great work!",
            "new_words": [],
        })


def test_api_chat_returns_401_without_key_and_403_without_chat_scope(chat_client):
    client, TestSession = chat_client
    unauthenticated = client.post("/api/v1/chat", json=VALID_CHAT)
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "invalid_api_key"

    with TestSession() as db:
        token, _ = create_api_key(db, "no chat scope", ["vocabulary:write"])
    forbidden = client.post("/api/v1/chat", json=VALID_CHAT, headers={"X-API-Key": token})
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "missing_scope"


def test_ui_chat_rejects_same_language_and_overlong_message(chat_client):
    client, _ = chat_client
    same_language = client.post("/ui/chat", json={**VALID_CHAT, "native_language": "es"})
    assert same_language.status_code == 422

    too_long = client.post("/ui/chat", json={**VALID_CHAT, "message": "a" * 501})
    assert too_long.status_code == 422


def test_mistakes_are_cookie_owned_and_deduplicated(chat_client):
    client, TestSession = chat_client
    body = {
        "target_language": "es",
        "native_language": "en",
        "mistakes": [{
            "original": "Yo soy tiene hambre",
            "corrected": "Tengo hambre",
            "category": "grammar",
            "explanation": "Use tener to express hunger.",
            "severity": "major",
        }],
    }
    first = client.post("/ui/chat/save-mistakes", json=body)
    assert first.status_code == 201
    assert first.json() == {"saved": 1, "total": 1}

    duplicate = client.post("/ui/chat/save-mistakes", json=body)
    assert duplicate.status_code == 201
    assert duplicate.json() == {"saved": 0, "total": 1}

    notebook = client.get("/ui/mistakes")
    assert notebook.status_code == 200
    entries = notebook.json()
    assert len(entries) == 1
    assert entries[0]["corrected"] == "Tengo hambre"
    assert entries[0]["language"] == "es"
    assert entries[0]["native_language"] == "en"
    assert entries[0]["severity"] == "major"
    with TestSession() as db:
        assert db.query(MistakeNotebook).count() == 1


def test_extension_manifest_uses_limited_permissions():
    import json
    from pathlib import Path

    manifest = json.loads(Path("extension/manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["permissions"]) == {"sidePanel", "storage", "contextMenus"}
    assert "host_permissions" not in manifest
    assert set(manifest["optional_host_permissions"]) == {
        "https://*/*", "http://localhost/*", "http://127.0.0.1/*"
    }
    assert "content_scripts" not in manifest
    assert "scripting" not in manifest["permissions"]


def test_extension_origin_can_preflight_chat_api(chat_client):
    client, _ = chat_client
    origin = "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    response = client.options(
        "/api/v1/chat",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_chat_api_emits_privacy_safe_mistake_webhook(chat_client, monkeypatch):
    import app.routers.chat as chat_routes

    client, TestSession = chat_client
    with TestSession() as db:
        token, _ = create_api_key(db, "chat key", ["chat:write"])

    result = ChatResponse.model_validate({
        "target_language": "es",
        "native_language": "en",
        "reply": "¿Qué quieres comer?",
        "reply_translation": "What do you want to eat?",
        "has_mistakes": True,
        "corrected_message": "Tengo hambre",
        "mistakes": [{
            "original": "Yo soy tiene hambre",
            "corrected": "Tengo hambre",
            "category": "grammar",
            "explanation": "Use tener to express hunger.",
            "severity": "major",
        }],
        "encouragement": "¡Buen intento!",
        "new_words": [],
    })
    monkeypatch.setattr(chat_routes, "generate_chat_reply", lambda payload: result)
    queued = []
    monkeypatch.setattr(chat_routes, "queue_api_key_event", lambda _tasks, **kwargs: queued.append(kwargs))

    response = client.post("/api/v1/chat", json=VALID_CHAT, headers={"X-API-Key": token})
    assert response.status_code == 200
    assert response.json()["corrected_message"] == "Tengo hambre"
    assert len(queued) == 1
    event_data = queued[0]["data"]
    assert event_data["language"] == "es"
    assert event_data["counts"] == {"grammar": 1}
    assert event_data["corrected_message"] == "Tengo hambre"
    assert "original" not in event_data
    assert VALID_CHAT["message"] not in str(event_data)


def test_chat_api_openapi_includes_example_and_chat_scope(chat_client):
    client, _ = chat_client
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/api/v1/chat"]["post"]
    assert operation["security"] == [{"BearerAuth": []}, {"XAPIKey": []}]
    request_schema = schema["components"]["schemas"]["ChatRequest"]
    assert request_schema["examples"][0]["scenario"] == "free_chat"
    assert "chat:write" in API_SCOPES
