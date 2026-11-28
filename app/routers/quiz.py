import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import Field, create_model
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.llm import LLMError, generate_structured
from app.models import QuizSession
from app.prompts import quiz_evaluation_prompt, quiz_prompt
from app.schemas import (
    QuizAIOutput,
    QuizEvaluationAIOutput,
    QuizEvaluationRequest,
    QuizEvaluationResponse,
    QuizGenerateRequest,
    QuizPublicQuestion,
    QuizQuestionDraft,
    QuizResponse,
)
from app.security import ApiProblem, APIKey, require_scope
from app.webhooks import queue_api_key_event

router = APIRouter(prefix="/api/v1/quiz", tags=["Quiz"])


def generate_quiz_session(
    db: Session, payload: QuizGenerateRequest, *, owner_type: str, owner_id: str
) -> QuizResponse:
    exact_schema = create_model(
        f"QuizOutput{payload.question_count}",
        __base__=QuizAIOutput,
        questions=(list[QuizQuestionDraft], Field(..., min_length=payload.question_count, max_length=payload.question_count)),
    )
    output = generate_structured(quiz_prompt(payload), exact_schema)
    stored_questions: list[dict] = []
    public_questions: list[QuizPublicQuestion] = []
    for draft in output.questions:
        question_id = str(uuid.uuid4())
        stored = {"id": question_id, **draft.model_dump(mode="json")}
        stored_questions.append(stored)
        public_questions.append(
            QuizPublicQuestion(
                id=question_id,
                question_type=draft.question_type,
                prompt=draft.prompt,
                options=draft.options,
            )
        )

    quiz_id = str(uuid.uuid4())
    session = QuizSession(
        id=quiz_id,
        owner_type=owner_type,
        owner_id=owner_id,
        target_language=payload.target_language,
        native_language=payload.native_language,
        cefr_level=payload.cefr_level,
        topic=payload.topic,
        questions=stored_questions,
    )
    db.add(session)
    db.commit()
    return QuizResponse(
        quiz_id=quiz_id,
        target_language=payload.target_language,
        native_language=payload.native_language,
        cefr_level=payload.cefr_level,
        topic=payload.topic,
        questions=public_questions,
    )


def evaluate_quiz_answer(
    db: Session,
    payload: QuizEvaluationRequest,
    *,
    owner_type: str,
    owner_id: str,
) -> QuizEvaluationResponse:
    session = db.scalar(
        select(QuizSession).where(
            QuizSession.id == payload.quiz_id,
            QuizSession.owner_type == owner_type,
            QuizSession.owner_id == owner_id,
        )
    )
    if session is None:
        raise ApiProblem(404, "quiz_not_found", "That quiz was not found. Start a new quiz and try again.")
    if (session.target_language, session.native_language) != (payload.target_language, payload.native_language):
        raise ApiProblem(422, "language_pair_mismatch", "Use the same target and native languages that were selected when this quiz started.")
    question = next((item for item in session.questions if item.get("id") == payload.question_id), None)
    if question is None:
        raise ApiProblem(404, "question_not_found", "That quiz question was not found.")
    output = generate_structured(
        quiz_evaluation_prompt(
            target_language=payload.target_language,
            native_language=payload.native_language,
            question=question,
            user_answer=payload.user_answer,
        ),
        QuizEvaluationAIOutput,
    )
    return QuizEvaluationResponse.model_validate(output.model_dump())


@router.post(
    "/generate",
    response_model=QuizResponse,
    summary="Generate a quiz",
    description="Creates multiple-choice, fill-in-the-blank and translation questions. Correct answers stay server-side until evaluation. Requires quiz:write.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 422: {"description": "Invalid request"}, 429: {"description": "Rate limit reached"}, 502: {"description": "AI tutor unavailable"}},
)
def generate_quiz(
    payload: QuizGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("quiz:write")),
) -> QuizResponse:
    try:
        result = generate_quiz_session(db, payload, owner_type="api_key", owner_id=key.id)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_api_key_event(
        background_tasks,
        key=key,
        event_type="quiz.generated",
        data=result.model_dump(mode="json"),
    )
    return result


@router.post(
    "/evaluate",
    response_model=QuizEvaluationResponse,
    summary="Evaluate a quiz answer",
    description="Grades one answer against the server-held answer key. Free-text answers are evaluated by Gemini in the selected language pair. Requires quiz:write.",
    responses={401: {"description": "Missing or invalid API key"}, 403: {"description": "Missing scope"}, 404: {"description": "Quiz or question not found"}, 422: {"description": "Invalid request or language pair"}, 429: {"description": "Rate limit reached"}, 502: {"description": "AI tutor unavailable"}},
)
def evaluate_quiz(
    payload: QuizEvaluationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    key: APIKey = Depends(require_scope("quiz:write")),
) -> QuizEvaluationResponse:
    try:
        result = evaluate_quiz_answer(db, payload, owner_type="api_key", owner_id=key.id)
    except LLMError as exc:
        raise ApiProblem(502, "ai_unavailable", str(exc)) from None
    queue_api_key_event(
        background_tasks,
        key=key,
        event_type="quiz.evaluated",
        data={"quiz_id": payload.quiz_id, "question_id": payload.question_id, **result.model_dump()},
    )
    return result
