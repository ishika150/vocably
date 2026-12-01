from collections import Counter

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.llm import LLMError
from app.models import APIKey, MistakeNotebook
from app.routers.ui import browser_owner, require_ui_limit
from app.schemas import (
    ChatRequest,
    ChatResponse,
    MistakeNotebookEntry,
    MistakeSaveRequest,
    MistakesSaved,
)
from app.security import ApiProblem, require_scope
from app.services.chat import generate_chat_reply
from app.webhooks import queue_api_key_event, queue_webhook_event

router = APIRouter(tags=["Chat tutor"])
api_router = APIRouter(prefix="/api/v1")
ui_router = APIRouter(prefix="/ui", dependencies=[Depends(require_ui_limit)])


def _mistake_event_data(result: ChatResponse) -> dict:
    counts = Counter(mistake.category for mistake in result.mistakes)
    return {
        "language": result.target_language,
        "categories": sorted(counts),
        "counts": dict(counts),
        # Only the corrected message is included; the original/raw learner text is omitted.
        "corrected_message": result.corrected_message,
    }


def _chat_reply(payload: ChatRequest) -> ChatResponse:
    try:
        return generate_chat_reply(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None


@api_router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat with a mistake-catching tutor",
    description=(
        "Replies naturally in the target language and analyzes only the latest message for mistakes. "
        "The client supplies up to ten recent history entries. Requires chat:write; API-key rate limits apply."
    ),
    responses={
        401: {"description": "Missing or invalid API key"},
        403: {"description": "The API key lacks chat:write"},
        422: {"description": "Invalid request or same target/native language"},
        429: {"description": "API-key rate limit reached"},
        502: {"description": "AI tutor unavailable"},
    },
)
def api_chat(
    payload: ChatRequest,
    background_tasks: BackgroundTasks,
    key: APIKey = Depends(require_scope("chat:write")),
) -> ChatResponse:
    result = _chat_reply(payload)
    if result.has_mistakes:
        queue_api_key_event(
            background_tasks,
            key=key,
            event_type="chat.mistake_detected",
            data=_mistake_event_data(result),
        )
    return result


@ui_router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Chat with Vocably",
    responses={
        422: {"description": "Invalid request or same target/native language"},
        429: {"description": "Browser practice rate limit reached"},
        502: {"description": "AI tutor unavailable"},
    },
)
def ui_chat(
    payload: ChatRequest,
    background_tasks: BackgroundTasks,
    session_id: str = Depends(browser_owner),
) -> ChatResponse:
    result = _chat_reply(payload)
    if result.has_mistakes:
        queue_webhook_event(
            background_tasks,
            owner_type="browser",
            owner_id=session_id,
            event_type="chat.mistake_detected",
            data=_mistake_event_data(result),
        )
    return result


@ui_router.post(
    "/chat/save-mistakes",
    response_model=MistakesSaved,
    status_code=201,
    summary="Save chat corrections to the private mistake notebook",
)
def save_mistakes(
    payload: MistakeSaveRequest,
    db: Session = Depends(get_db),
    session_id: str = Depends(browser_owner),
) -> MistakesSaved:
    saved = 0
    for mistake in payload.mistakes:
        exists = db.scalar(
            select(MistakeNotebook.id).where(
                MistakeNotebook.session_id == session_id,
                MistakeNotebook.language == payload.target_language,
                MistakeNotebook.native_language == payload.native_language,
                MistakeNotebook.original == mistake.original,
                MistakeNotebook.corrected == mistake.corrected,
                MistakeNotebook.category == mistake.category,
            )
        )
        if exists:
            continue
        db.add(
            MistakeNotebook(
                session_id=session_id,
                language=payload.target_language,
                native_language=payload.native_language,
                original=mistake.original,
                corrected=mistake.corrected,
                category=mistake.category,
                explanation=mistake.explanation,
                severity=mistake.severity,
            )
        )
        saved += 1
    if saved:
        db.commit()
    total = db.scalar(
        select(func.count(MistakeNotebook.id)).where(MistakeNotebook.session_id == session_id)
    ) or 0
    return MistakesSaved(saved=saved, total=int(total))


@ui_router.get(
    "/mistakes",
    response_model=list[MistakeNotebookEntry],
    summary="Read the private mistake notebook",
)
def get_mistakes(
    db: Session = Depends(get_db),
    session_id: str = Depends(browser_owner),
) -> list[MistakeNotebookEntry]:
    rows = db.scalars(
        select(MistakeNotebook)
        .where(MistakeNotebook.session_id == session_id)
        .order_by(MistakeNotebook.created_at.desc())
        .limit(100)
    ).all()
    return [
        MistakeNotebookEntry(
            id=row.id,
            session_id=row.session_id,
            language=row.language,
            native_language=row.native_language,
            original=row.original,
            corrected=row.corrected,
            category=row.category,
            explanation=row.explanation,
            severity=row.severity,
            created_at=row.created_at,
        )
        for row in rows
    ]


router.include_router(api_router)
router.include_router(ui_router)
