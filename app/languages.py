from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native_name: str
    speech_code: str


# The canonical language list. Schemas, prompts, templates and speech controls derive from it.
LANGUAGES: tuple[Language, ...] = (
    Language("en", "English", "English", "en-US"),
    Language("es", "Spanish", "Español", "es-ES"),
    Language("fr", "French", "Français", "fr-FR"),
    Language("de", "German", "Deutsch", "de-DE"),
    Language("it", "Italian", "Italiano", "it-IT"),
    Language("pt", "Portuguese", "Português", "pt-BR"),
    Language("ja", "Japanese", "日本語", "ja-JP"),
    Language("ko", "Korean", "한국어", "ko-KR"),
    Language("hi", "Hindi", "हिन्दी", "hi-IN"),
    Language("kn", "Kannada", "ಕನ್ನಡ", "kn-IN"),
)

_LANGUAGE_BY_CODE = {language.code: language for language in LANGUAGES}
LANGUAGE_CODES = tuple(language.code for language in LANGUAGES)


def get_language(code: str) -> Language:
    try:
        return _LANGUAGE_BY_CODE[code]
    except KeyError as exc:
        raise ValueError("Choose one of Vocably's supported languages.") from exc


def language_payload() -> list[dict[str, str]]:
    return [asdict(language) for language in LANGUAGES]
