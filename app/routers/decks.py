from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Deck, VocabCard
from app.schemas import DeckCreateRequest, DeckDetail, DeckSummary, DeckCardResponse
from app.security import ApiProblem, APIKey, require_api_key, require_scope
from app.webhooks import queue_api_key_event

router = APIRouter(prefix="/api/v1/decks", tags=["Decks"])


def make_deck(db: Session, payload: DeckCreateRequest, *, owner_type: str, owner_id: str) -> Deck:
    deck = Deck(
        owner_type=owner_type,
        owner_id=owner_id,
        name=payload.name,
        target_language=payload.target_language,
        native_language=payload.native_language,
    )
    db.add(deck)
    db.commit()
    db.refresh(deck)
    return deck


def deck_summary(db: Session, deck: Deck) -> DeckSummary:
    count = db.scalar(select(func.count(VocabCard.id)).where(VocabCard.deck_id == deck.id)) or 0
    return DeckSummary(
        id=deck.id,
        name=deck.name,
        target_language=deck.target_language,
        native_language=deck.native_language,
        card_count=int(count),
        created_at=deck.created_at,
    )


def deck_detail(db: Session, deck: Deck) -> DeckDetail:
    summary = deck_summary(db, deck)
    cards = db.scalars(
        select(VocabCard).where(VocabCard.deck_id == deck.id).order_by(VocabCard.created_at, VocabCard.id)
    ).all()
    return DeckDetail(
        **summary.model_dump(),
        cards=[
            DeckCardResponse(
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
            for card in cards
        ],
    )


def find_owned_deck(db: Session, deck_id: str, owner_type: str, owner_id: str) -> Deck:
    deck = db.scalar(
        select(Deck).where(
            Deck.id == deck_id,
            Deck.owner_type == owner_type,
            Deck.owner_id == owner_id,
        )
    )
    if deck is None:
        raise ApiProblem(404, "deck_not_found", "That deck was not found.")
    return deck


@router.get(
    "",
    response_model=list[DeckSummary],
    summary="List your decks",
    description="Lists decks owned by the authenticated API key. Any valid API key may read its own decks.",
    responses={401: {"description": "Missing or invalid API key"}, 429: {"description": "Rate limit reached"}},
)
def list_decks(db: Session = Depends(get_db), key: APIKey = Depends(require_api_key)) -> list[DeckSummary]:
    decks = db.scalars(
        select(Deck).where(Deck.owner_type == "api_key", Deck.owner_id == key.id).order_by(Deck.created_at.desc())
    ).all()
    return [deck_summary(db, deck) for deck in decks]


@router.post(
    "",
    response_model=DeckSummary,
    status_code=201,
    summary="Create a deck",
    description="Creates an empty deck tied to the API key and its selected language pair. Requires vocabulary:write.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid request"}, 429: {"description": "Rate limit reached"}},
)
def create_deck(
    payload: DeckCreateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("vocabulary:write")),
) -> DeckSummary:
    deck = make_deck(db, payload, owner_type="api_key", owner_id=key.id)
    result = deck_summary(db, deck)
    queue_api_key_event(
        background_tasks,
        key=key,
        event_type="deck.created",
        data=result.model_dump(mode="json"),
    )
    return result


@router.get(
    "/{deck_id}",
    response_model=DeckDetail,
    summary="Get a deck and its cards",
    responses={401: {"description": "Missing or invalid API key"}, 404: {"description": "Deck not found"}, 429: {"description": "Rate limit reached"}},
)
def get_deck(
    deck_id: str,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_api_key),
) -> DeckDetail:
    deck = find_owned_deck(db, deck_id, "api_key", key.id)
    return deck_detail(db, deck)
