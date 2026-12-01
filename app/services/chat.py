from app.llm import generate_structured
from app.prompts import chat_prompt
from app.schemas import ChatAIOutput, ChatRequest, ChatResponse


def generate_chat_reply(payload: ChatRequest) -> ChatResponse:
    """Generate one stateless tutor reply and check only the newest learner message."""
    output = generate_structured(chat_prompt(payload), ChatAIOutput)

    # Require every reported error to quote text that actually occurs in the latest
    # message. This is a lightweight guard against invented or history-only errors.
    latest = payload.message.casefold()
    verified_mistakes = [
        mistake for mistake in output.mistakes
        if mistake.original.strip().casefold() in latest
    ]
    if not verified_mistakes:
        output.has_mistakes = False
        output.mistakes = []
        output.corrected_message = payload.message
    else:
        output.has_mistakes = True
        output.mistakes = verified_mistakes

    return ChatResponse(
        target_language=payload.target_language,
        native_language=payload.native_language,
        **output.model_dump(),
    )
