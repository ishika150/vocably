from fastapi import APIRouter

from app.languages import language_payload

router = APIRouter(tags=["Health and language metadata"])


@router.get("/health", summary="Health check", description="Lightweight public service check.")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "Vocably"}


@router.get(
    "/api/v1/languages",
    summary="List supported languages",
    description="Public bootstrap endpoint listing the ten language codes, names, native names and Web Speech API locales. No API key is required.",
)
def supported_languages() -> dict[str, list[dict[str, str]]]:
    return {"languages": language_payload()}
