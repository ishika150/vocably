from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import Field, create_model

from app.llm import LLMError, generate_structured
from app.prompts import vocabulary_prompt
from app.schemas import StrictModel, VocabularyItem, VocabularyRequest, VocabularyResponse
from app.security import ApiProblem, APIKey, require_scope
from app.webhooks import queue_api_key_event

router = APIRouter(prefix="/api/v1/vocabulary", tags=["Vocabulary"])


def generate_vocabulary_result(payload: VocabularyRequest) -> VocabularyResponse:
    exact_schema = create_model(
        f"VocabularyOutput{payload.word_count}",
        __base__=StrictModel,
        items=(list[VocabularyItem], Field(..., min_length=payload.word_count, max_length=payload.word_count)),
    )
    output = generate_structured(vocabulary_prompt(payload), exact_schema)
    return VocabularyResponse(
        target_language=payload.target_language,
        native_language=payload.native_language,
        cefr_level=payload.cefr_level,
        topic=payload.topic,
        items=output.items,
    )


@router.post(
    "/generate",
    response_model=VocabularyResponse,
    summary="Generate vocabulary practice",
    description="Generates 3–15 vocabulary entries with translations, pronunciation, two examples and memory tips. Requires the vocabulary:write scope.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid request"}, 429: {"description": "Rate limit reached"}, 502: {"description": "AI tutor unavailable"}},
)
def generate_vocabulary(
    payload: VocabularyRequest,
    background_tasks: BackgroundTasks,
    key: APIKey = Depends(require_scope("vocabulary:write")),
) -> VocabularyResponse:
    try:
        result = generate_vocabulary_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_api_key_event(
        background_tasks,
        key=key,
        event_type="vocabulary.generated",
        data=result.model_dump(mode="json"),
    )
    return result
