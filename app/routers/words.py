from fastapi import APIRouter, Depends
from app.llm import LLMError, generate_structured
from app.prompts import word_explain_prompt
from app.schemas import WordExplainAIOutput, WordExplainRequest, WordExplainResponse
from app.security import ApiProblem, APIKey, require_scope

router = APIRouter(prefix="/api/v1/words", tags=["Word Explainer"])


def explain_word_result(payload: WordExplainRequest) -> WordExplainResponse:
    output = generate_structured(word_explain_prompt(payload), WordExplainAIOutput)
    return WordExplainResponse(
        target_language=payload.target_language,
        native_language=payload.native_language,
        **output.model_dump(),
    )


@router.post(
    "/explain",
    response_model=WordExplainResponse,
    summary="Explain a word",
    description="Explains meaning, usage, formality, pronunciation, common mistakes and similar words. Requires words:write.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid request"}, 429: {"description": "Rate limit reached"}, 502: {"description": "AI tutor unavailable"}},
)
def explain_word(
    payload: WordExplainRequest,
    key: APIKey = Depends(require_scope("words:write")),
) -> WordExplainResponse:
    try:
        return explain_word_result(payload)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
