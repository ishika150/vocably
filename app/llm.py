import logging
import time
import json
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import settings

ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMError(Exception):
    """Safe-to-show message for an unavailable or invalid AI response."""


_FRIENDLY_FAILURE = "The AI tutor is having trouble right now. Please try again shortly."


def _parse_response(response, response_model: type[ModelT]) -> ModelT:
    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        if isinstance(parsed, response_model):
            return parsed
        return response_model.model_validate(parsed)
    text = getattr(response, "text", None)
    if not text:
        raise ValueError("Empty model response")
    return response_model.model_validate_json(text)


logger = logging.getLogger("vocably.llm")


def generate_structured(prompt: str, response_model: type[ModelT]) -> ModelT:
    """Call Gemini with JSON schema output; retry on overload and on invalid output."""
    api_key = settings.gemini_api_key.get_secret_value().strip()
    if not api_key:
        raise LLMError("The AI tutor is not configured yet. Ask the site owner to add the Gemini key on the server.")

    client = genai.Client(api_key=api_key)
    current_prompt = prompt
    schema_retry_used = False

    for attempt in range(4):
        try:
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=current_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_model,
                    temperature=0.35,
                ),
            )
            return _parse_response(response, response_model)
        except (ValidationError, ValueError, TypeError, json.JSONDecodeError) as exc:
            logger.error("Gemini output invalid (%s): %s", type(exc).__name__, str(exc)[:500])
            if not schema_retry_used:
                schema_retry_used = True
                current_prompt = (
                    prompt
                    + "\nYour previous response did not match the required schema. Regenerate the entire answer, "
                    + "checking every required field, list length, and allowed value. Return valid structured data only."
                )
                continue
            raise LLMError(_FRIENDLY_FAILURE) from None
        except Exception as exc:
            logger.error("Gemini call failed (%s): %s", type(exc).__name__, str(exc)[:500])
            text = str(exc)
            overloaded = "503" in text or "429" in text or "UNAVAILABLE" in text
            if overloaded and attempt < 3:
                time.sleep(2 ** attempt)  # waits 1s, 2s, 4s
                continue
            raise LLMError(_FRIENDLY_FAILURE) from None
    raise LLMError(_FRIENDLY_FAILURE)
