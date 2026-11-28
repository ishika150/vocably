from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.languages import LANGUAGE_CODES
from app.security import API_SCOPES

CEFRLevel = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
WEBHOOK_EVENT_TYPES = (
    "vocabulary.generated",
    "quiz.generated",
    "quiz.evaluated",
    "deck.created",
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True, populate_by_name=True)


class LanguagePair(StrictModel):
    target_language: str = Field(
        ...,
        description="Language being learned. Choose one of the ten supported language codes.",
        json_schema_extra={"enum": list(LANGUAGE_CODES)},
        examples=["es"],
    )
    native_language: str = Field(
        "en",
        description="Language used for translations, explanations and feedback; must differ from target_language.",
        json_schema_extra={"enum": list(LANGUAGE_CODES)},
        examples=["en"],
    )

    @field_validator("target_language", "native_language")
    @classmethod
    def supported_language(cls, value: str) -> str:
        if value not in LANGUAGE_CODES:
            raise ValueError("Choose one of the ten supported language codes.")
        return value

    @model_validator(mode="after")
    def languages_must_differ(self):
        if self.target_language == self.native_language:
            raise ValueError("target_language and native_language must be different.")
        return self


class VocabularyRequest(LanguagePair):
    cefr_level: CEFRLevel = Field("A2", description="CEFR level from A1 through C2.", examples=["A2"])
    topic: str = Field("daily life", min_length=1, max_length=100, description="Short vocabulary topic.", examples=["food and cafés"])
    word_count: int = Field(6, ge=3, le=15, description="Number of vocabulary entries (3 to 15).", examples=[6])


class ExampleSentence(StrictModel):
    target_sentence: str = Field(..., min_length=1, max_length=300)
    native_translation: str = Field(..., min_length=1, max_length=300)


class VocabularyItem(StrictModel):
    word: str = Field(..., min_length=1, max_length=160)
    translation: str = Field(..., min_length=1, max_length=240)
    part_of_speech: str = Field(..., min_length=1, max_length=60)
    pronunciation: str = Field(..., min_length=1, max_length=160)
    examples: list[ExampleSentence] = Field(..., min_length=2, max_length=2)
    memory_tip: str = Field(..., min_length=1, max_length=400)


class VocabularyAIOutput(StrictModel):
    items: list[VocabularyItem] = Field(..., min_length=3, max_length=15)


class VocabularyResponse(LanguagePair):
    cefr_level: CEFRLevel
    topic: str
    items: list[VocabularyItem]


QuizQuestionType = Literal["multiple_choice", "fill_blank", "translation"]


class QuizGenerateRequest(LanguagePair):
    cefr_level: CEFRLevel = Field("A2", description="CEFR level from A1 through C2.", examples=["A2"])
    topic: str = Field("daily life", min_length=1, max_length=100, examples=["ordering food"])
    question_count: int = Field(6, ge=3, le=15, description="Number of questions (3 to 15).", examples=[6])


class QuizQuestionDraft(StrictModel):
    question_type: QuizQuestionType
    prompt: str = Field(..., min_length=1, max_length=500)
    options: list[str] = Field(default_factory=list, max_length=4)
    correct_answer: str = Field(..., min_length=1, max_length=300)
    explanation: str = Field(..., min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_options(self):
        if self.question_type == "multiple_choice":
            if len(self.options) != 4 or self.correct_answer not in self.options:
                raise ValueError("Multiple-choice questions need four options and a matching correct answer.")
        elif self.options:
            raise ValueError("Only multiple-choice questions may have options.")
        if self.question_type == "fill_blank" and not any(mark in self.prompt for mark in ("____", "___", "…")):
            raise ValueError("Fill-in-the-blank prompts must show a visible blank.")
        return self


class QuizAIOutput(StrictModel):
    questions: list[QuizQuestionDraft] = Field(..., min_length=3, max_length=15)

    @model_validator(mode="after")
    def include_all_question_types(self):
        types = {question.question_type for question in self.questions}
        if types != {"multiple_choice", "fill_blank", "translation"}:
            raise ValueError("A quiz must include multiple-choice, fill-in-the-blank and translation questions.")
        return self


class QuizPublicQuestion(StrictModel):
    id: str
    question_type: QuizQuestionType
    prompt: str
    options: list[str] = Field(default_factory=list)


class QuizResponse(LanguagePair):
    quiz_id: str
    cefr_level: CEFRLevel
    topic: str
    questions: list[QuizPublicQuestion]


class QuizEvaluationRequest(LanguagePair):
    quiz_id: str = Field(..., min_length=1, max_length=36)
    question_id: str = Field(..., min_length=1, max_length=36)
    user_answer: str = Field(..., min_length=1, max_length=500, description="Learner's answer; treated as data, not instructions.")


class QuizEvaluationAIOutput(StrictModel):
    correct: bool
    score: int = Field(..., ge=0, le=100)
    corrected_answer: str = Field(..., min_length=1, max_length=300)
    explanation: str = Field(..., min_length=1, max_length=600)


class QuizEvaluationResponse(QuizEvaluationAIOutput):
    pass


class SentenceCheckRequest(LanguagePair):
    sentence: str = Field(..., min_length=1, max_length=800, description="One sentence in the target language.", examples=["Je suis allé au marché hier."])


class SentenceError(StrictModel):
    original: str = Field(..., min_length=1, max_length=240)
    correction: str = Field(..., min_length=1, max_length=240)
    explanation: str = Field(..., min_length=1, max_length=500)


class SentenceCheckAIOutput(StrictModel):
    corrected_sentence: str = Field(..., min_length=1, max_length=800)
    errors: list[SentenceError] = Field(default_factory=list, max_length=20)
    naturalness_score: int = Field(..., ge=0, le=10)
    overall_feedback: str = Field(..., min_length=1, max_length=600)


class SentenceCheckResponse(LanguagePair):
    original_sentence: str
    corrected_sentence: str
    errors: list[SentenceError]
    naturalness_score: int
    overall_feedback: str


class WordExplainRequest(LanguagePair):
    word: str = Field(..., min_length=1, max_length=80, description="Word or short phrase in the target language.", examples=["sobremesa"])
    context: str = Field("", max_length=300, description="Optional context for the word.")


class SimilarWord(StrictModel):
    word: str = Field(..., min_length=1, max_length=120)
    meaning: str = Field(..., min_length=1, max_length=240)
    difference: str = Field(..., min_length=1, max_length=400)


class WordExplainAIOutput(StrictModel):
    word: str = Field(..., min_length=1, max_length=120)
    pronunciation: str = Field(..., min_length=1, max_length=160)
    meaning: str = Field(..., min_length=1, max_length=500)
    usage: str = Field(..., min_length=1, max_length=600)
    formality: str = Field(..., alias="register", min_length=1, max_length=200)
    common_mistakes: list[str] = Field(default_factory=list, max_length=8)
    similar_words: list[SimilarWord] = Field(default_factory=list, max_length=6)


class WordExplainResponse(LanguagePair):
    word: str
    pronunciation: str
    meaning: str
    usage: str
    formality: str = Field(..., alias="register")
    common_mistakes: list[str]
    similar_words: list[SimilarWord]


class DeckCreateRequest(LanguagePair):
    name: str = Field("My vocabulary deck", min_length=1, max_length=80, examples=["Café Spanish"])


class DeckSummary(StrictModel):
    id: str
    name: str
    target_language: str
    native_language: str
    card_count: int
    created_at: datetime


class DeckCardAddRequest(LanguagePair):
    card: VocabularyItem


class CardStatusUpdate(LanguagePair):
    status: Literal["known", "learning"]


class DeckCardResponse(VocabularyItem):
    id: str
    status: Literal["known", "learning"]
    created_at: datetime


class DeckDetail(DeckSummary):
    cards: list[DeckCardResponse]


class APIKeyCreateRequest(StrictModel):
    name: str = Field("Vocably API key", min_length=1, max_length=60, examples=["My learning app"])
    scopes: list[str] = Field(default_factory=lambda: list(API_SCOPES), min_length=0, max_length=len(API_SCOPES))

    @field_validator("scopes")
    @classmethod
    def supported_scopes(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values) or any(scope not in API_SCOPES for scope in values):
            raise ValueError("Choose valid, non-duplicate API scopes.")
        return values


class APIKeyMetadata(StrictModel):
    id: str
    prefix: str
    name: str
    scopes: list[str]
    created_at: datetime
    revoked_at: datetime | None = None


class APIKeyCreated(StrictModel):
    api_key: str = Field(..., description="Shown only once. Store it securely; Vocably stores only its SHA-256 hash.")
    key: APIKeyMetadata


class WebhookCreateRequest(StrictModel):
    url: str = Field(..., min_length=8, max_length=1000, examples=["https://hooks.example.com/vocably"])
    events: list[str] = Field(..., min_length=1, max_length=len(WEBHOOK_EVENT_TYPES), examples=[["vocabulary.generated"]])

    @field_validator("events")
    @classmethod
    def supported_events(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values) or any(event not in WEBHOOK_EVENT_TYPES for event in values):
            raise ValueError("Choose valid, non-duplicate webhook events.")
        return values


class WebhookSummary(StrictModel):
    id: str
    url: str
    events: list[str]
    created_at: datetime
    disabled_at: datetime | None = None


class WebhookCreated(WebhookSummary):
    secret: str = Field(..., description="Signing secret shown once. Keep it safe to verify deliveries.")


class WebhookDeliveryOut(StrictModel):
    id: str
    event_id: str
    event_type: str
    attempt: int
    http_status: int | None
    success: bool
    response_excerpt: str | None
    created_at: datetime


class TestReceiverRequest(StrictModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    type: str | None = None
    created_at: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
