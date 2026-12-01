from datetime import datetime, time as day_time, timedelta, timezone
from pathlib import Path
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.languages import language_payload
from app.llm import LLMError
from app.models import APIKey, Deck, VocabCard, Webhook, WebhookDelivery
from app.ratelimit import UI_LIMITER
from app.routers.decks import deck_detail, deck_summary, find_owned_deck, make_deck
from app.routers.keys import key_metadata
from app.routers.quiz import evaluate_quiz_answer, generate_quiz_session
from app.routers.sentence import check_sentence_result
from app.routers.vocabulary import generate_vocabulary_result
from app.routers.webhooks import create_webhook_record, webhook_summary
from app.routers.words import explain_word_result
from app.schemas import (
    APIKeyCreateRequest,
    APIKeyCreated,
    CardStatusUpdate,
    DeckCardAddRequest,
    DeckCardResponse,
    DeckCreateRequest,
    DeckDetail,
    DeckSummary,
    QuizEvaluationRequest,
    QuizEvaluationResponse,
    QuizGenerateRequest,
    QuizResponse,
    SentenceCheckRequest,
    SentenceCheckResponse,
    VocabularyRequest,
    VocabularyResponse,
    WebhookCreateRequest,
    WebhookCreated,
    WebhookDeliveryOut,
    WebhookSummary,
    WEBHOOK_EVENT_TYPES,
    WordExplainRequest,
    WordExplainResponse,
)
from app.security import API_SCOPES, ApiProblem, client_ip, create_api_key, hash_ip_address
from app.webhooks import queue_webhook_event

APP_DIR = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.globals["languages"] = language_payload()
templates.env.globals["api_scopes"] = list(API_SCOPES)
templates.env.globals["webhook_events"] = list(WEBHOOK_EVENT_TYPES)

router = APIRouter(tags=["Browser UI"])


def set_browser_cookie(request: Request, response: Response) -> str:
    browser_id = request.cookies.get("vocably_browser", "")
    try:
        browser_id = str(uuid.UUID(browser_id))
    except (ValueError, AttributeError):
        browser_id = str(uuid.uuid4())
        forwarded_proto = request.headers.get("x-forwarded-proto", "")
        response.set_cookie(
            "vocably_browser",
            browser_id,
            max_age=60 * 60 * 24 * 365,
            httponly=True,
            samesite="lax",
            secure=forwarded_proto == "https" or request.url.scheme == "https",
        )
    return browser_id


def browser_owner(request: Request, response: Response) -> str:
    return set_browser_cookie(request, response)


def require_ui_limit(request: Request) -> None:
    allowed, retry_after = UI_LIMITER.allow(f"ui-ip:{client_ip(request)}", 20, 60)
    if not allowed:
        raise ApiProblem(
            429,
            "ui_rate_limit_exceeded",
            "You have made 20 practice requests in the last minute. Please pause briefly and try again.",
            {"Retry-After": str(retry_after)},
        )


def render_page(request: Request, name: str):
    response = templates.TemplateResponse(request=request, name=name, context={})
    set_browser_cookie(request, response)
    return response


@router.get("/", include_in_schema=False)
def home_page(request: Request):
    return render_page(request, "index.html")


@router.get("/practice", include_in_schema=False)
def practice_page(request: Request):
    return render_page(request, "practice.html")


@router.get("/developers", include_in_schema=False)
def developers_page(request: Request):
    return render_page(request, "developers.html")


ui_api = APIRouter(prefix="/ui", dependencies=[Depends(require_ui_limit)])


@ui_api.post("/vocabulary/generate", response_model=VocabularyResponse)
def ui_generate_vocabulary(
    payload: VocabularyRequest,
    background_tasks: BackgroundTasks,
    owner_id: str = Depends(browser_owner),
) -> VocabularyResponse:
    try:
        result = generate_vocabulary_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_webhook_event(
        background_tasks,
        owner_type="browser",
        owner_id=owner_id,
        event_type="vocabulary.generated",
        data=result.model_dump(mode="json"),
    )
    return result


@ui_api.post("/quiz/generate", response_model=QuizResponse)
def ui_generate_quiz(
    payload: QuizGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> QuizResponse:
    try:
        result = generate_quiz_session(db, payload, owner_type="browser", owner_id=owner_id)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_webhook_event(
        background_tasks,
        owner_type="browser",
        owner_id=owner_id,
        event_type="quiz.generated",
        data=result.model_dump(mode="json"),
    )
    return result


@ui_api.post("/quiz/evaluate", response_model=QuizEvaluationResponse)
def ui_evaluate_quiz(
    payload: QuizEvaluationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> QuizEvaluationResponse:
    try:
        result = evaluate_quiz_answer(db, payload, owner_type="browser", owner_id=owner_id)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_webhook_event(
        background_tasks,
        owner_type="browser",
        owner_id=owner_id,
        event_type="quiz.evaluated",
        data={"quiz_id": payload.quiz_id, "question_id": payload.question_id, **result.model_dump()},
    )
    return result


@ui_api.post("/sentence/check", response_model=SentenceCheckResponse)
def ui_check_sentence(payload: SentenceCheckRequest) -> SentenceCheckResponse:
    try:
        return check_sentence_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None


@ui_api.post("/words/explain", response_model=WordExplainResponse)
def ui_explain_word(payload: WordExplainRequest) -> WordExplainResponse:
    try:
        return explain_word_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None


@ui_api.get("/decks", response_model=list[DeckSummary])
def ui_list_decks(
    db: Session = Depends(get_db), owner_id: str = Depends(browser_owner)
) -> list[DeckSummary]:
    records = db.scalars(
        select(Deck)
        .where(Deck.owner_type == "browser", Deck.owner_id == owner_id)
        .order_by(Deck.created_at.desc())
    ).all()
    return [deck_summary(db, deck) for deck in records]


@ui_api.post("/decks", response_model=DeckSummary, status_code=201)
def ui_create_deck(
    payload: DeckCreateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> DeckSummary:
    deck = make_deck(db, payload, owner_type="browser", owner_id=owner_id)
    result = deck_summary(db, deck)
    queue_webhook_event(
        background_tasks,
        owner_type="browser",
        owner_id=owner_id,
        event_type="deck.created",
        data=result.model_dump(mode="json"),
    )
    return result


@ui_api.get("/decks/{deck_id}", response_model=DeckDetail)
def ui_get_deck(
    deck_id: str,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> DeckDetail:
    deck = find_owned_deck(db, deck_id, "browser", owner_id)
    return deck_detail(db, deck)


def card_response(card: VocabCard) -> DeckCardResponse:
    return DeckCardResponse(
        id=card.id,
        word=card.word,
        translation=card.translation,
        part_of_speech=card.part_of_speech,
        pronunciation=card.pronunciation,
        examples=card.examples,
        memory_tip=card.memory_tip,
        status=card.status,
        created_at=card.created_at,
    )


@ui_api.post("/decks/{deck_id}/cards", response_model=DeckCardResponse, status_code=201)
def ui_add_deck_card(
    deck_id: str,
    payload: DeckCardAddRequest,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> DeckCardResponse:
    deck = find_owned_deck(db, deck_id, "browser", owner_id)
    if (deck.target_language, deck.native_language) != (payload.target_language, payload.native_language):
        raise ApiProblem(422, "language_pair_mismatch", "This deck uses a different language pair. Create a deck for the selected languages.")
    existing = db.scalar(
        select(VocabCard).where(VocabCard.deck_id == deck.id, VocabCard.word == payload.card.word)
    )
    if existing is not None:
        return card_response(existing)
    card = VocabCard(
        deck_id=deck.id,
        word=payload.card.word,
        translation=payload.card.translation,
        part_of_speech=payload.card.part_of_speech,
        pronunciation=payload.card.pronunciation,
        examples=[example.model_dump() for example in payload.card.examples],
        memory_tip=payload.card.memory_tip,
        status="learning",
    )
    db.add(card)
    db.commit()
    db.refresh(card)
    return card_response(card)


@ui_api.patch("/cards/{card_id}", response_model=DeckCardResponse)
def ui_update_card_status(
    card_id: str,
    payload: CardStatusUpdate,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> DeckCardResponse:
    card = db.scalar(
        select(VocabCard)
        .join(Deck, Deck.id == VocabCard.deck_id)
        .where(
            VocabCard.id == card_id,
            Deck.owner_type == "browser",
            Deck.owner_id == owner_id,
        )
    )
    if card is None:
        raise ApiProblem(404, "card_not_found", "That flashcard was not found.")
    deck = find_owned_deck(db, card.deck_id, "browser", owner_id)
    if (deck.target_language, deck.native_language) != (payload.target_language, payload.native_language):
        raise ApiProblem(422, "language_pair_mismatch", "Use this deck's target and native languages to update the card.")
    card.status = payload.status
    db.commit()
    db.refresh(card)
    return card_response(card)


@ui_api.post("/keys", response_model=APIKeyCreated, status_code=201)
def ui_create_key(
    payload: APIKeyCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> APIKeyCreated:
    now = datetime.now(timezone.utc)
    day_start = datetime.combine(now.date(), day_time.min, tzinfo=timezone.utc)
    ip_hash = hash_ip_address(client_ip(request))
    created_today = db.scalar(
        select(func.count(APIKey.id)).where(
            APIKey.creator_ip_hash == ip_hash,
            APIKey.created_at >= day_start,
        )
    ) or 0
    if int(created_today) >= 3:
        tomorrow = day_start + timedelta(days=1)
        retry_after = max(1, int((tomorrow - now).total_seconds()))
        raise ApiProblem(
            429,
            "daily_key_limit",
            "This network has already created three keys today. Try again tomorrow.",
            {"Retry-After": str(retry_after)},
        )
    token, record = create_api_key(
        db,
        payload.name,
        payload.scopes,
        creator_ip_hash=ip_hash,
        browser_owner_id=owner_id,
    )
    return APIKeyCreated(api_key=token, key=key_metadata(record))


@ui_api.get("/webhooks", response_model=list[WebhookSummary])
def ui_list_webhooks(
    db: Session = Depends(get_db), owner_id: str = Depends(browser_owner)
) -> list[WebhookSummary]:
    records = db.scalars(
        select(Webhook)
        .where(Webhook.owner_type == "browser", Webhook.owner_id == owner_id, Webhook.disabled_at.is_(None))
        .order_by(Webhook.created_at.desc())
    ).all()
    return [webhook_summary(record) for record in records]


@ui_api.post("/webhooks", response_model=WebhookCreated, status_code=201)
def ui_create_webhook(
    payload: WebhookCreateRequest,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> WebhookCreated:
    return create_webhook_record(db, payload, owner_type="browser", owner_id=owner_id)


@ui_api.delete("/webhooks/{webhook_id}")
def ui_delete_webhook(
    webhook_id: str,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> dict[str, str | bool]:
    record = db.scalar(
        select(Webhook).where(
            Webhook.id == webhook_id,
            Webhook.owner_type == "browser",
            Webhook.owner_id == owner_id,
        )
    )
    if record is None:
        raise ApiProblem(404, "webhook_not_found", "That webhook was not found.")
    if record.disabled_at is None:
        record.disabled_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": record.id, "disabled": True}


@ui_api.get("/webhooks/{webhook_id}/deliveries", response_model=list[WebhookDeliveryOut])
def ui_webhook_deliveries(
    webhook_id: str,
    db: Session = Depends(get_db),
    owner_id: str = Depends(browser_owner),
) -> list[WebhookDeliveryOut]:
    record = db.scalar(
        select(Webhook).where(
            Webhook.id == webhook_id,
            Webhook.owner_type == "browser",
            Webhook.owner_id == owner_id,
        )
    )
    if record is None:
        raise ApiProblem(404, "webhook_not_found", "That webhook was not found.")
    rows = db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.webhook_id == record.id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(50)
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
        for item in rows
    ]


router.include_router(ui_api)
