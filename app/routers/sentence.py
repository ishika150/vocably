from fastapi import APIRouter, Depends
from app.llm import LLMError, generate_structured
from app.prompts import sentence_check_prompt
from app.schemas import SentenceCheckAIOutput, SentenceCheckRequest, SentenceCheckResponse
from app.security import ApiProblem, APIKey, require_scope

router = APIRouter(prefix="/api/v1/sentence", tags=["Sentence Checker"])


def check_sentence_result(payload: SentenceCheckRequest) -> SentenceCheckResponse:
    output = generate_structured(sentence_check_prompt(payload), SentenceCheckAIOutput)
    return SentenceCheckResponse(
        target_language=payload.target_language,
        native_language=payload.native_language,
        original_sentence=payload.sentence,
        **output.model_dump(),
    )


@router.post(
    "/check",
    response_model=SentenceCheckResponse,
    summary="Check a target-language sentence",
    description="Returns a correction, error explanations in the native language and a naturalness score out of 10. Requires sentence:write.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid request"}, 429: {"description": "Rate limit reached"}, 502: {"description": "AI tutor unavailable"}},
)
def check_sentence(
    payload: SentenceCheckRequest,
    key: APIKey = Depends(require_scope("sentence:write")),
) -> SentenceCheckResponse:
    try:
        return check_sentence_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
