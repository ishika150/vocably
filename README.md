# Vocably

Vocably is a small language-learning assistant built with Python, FastAPI, Gemini, SQLAlchemy and plain HTML/CSS/JavaScript. The browser never asks for a Gemini key: the key stays on the server in `.env`. The learning UI uses internal `/ui/...` routes; external apps use the authenticated `/api/v1/...` API.

## What it does

- Generates vocabulary with native-language translations, pronunciation, two example sentences and memory tips.
- Saves words into private, browser-owned decks; reviews them with 3D flashcards and Known / Still learning progress.
- Creates multiple-choice, fill-in-the-blank and translation quizzes. Correct answers stay on the server until evaluation.
- Checks target-language sentences and explains words with register, common mistakes and similar words.
- Supports English, Spanish, French, German, Italian, Portuguese, Japanese, Korean, Hindi and Kannada as either the target or native language. The two selected languages must differ; native language defaults to English.
- Creates API keys that are shown once and stored as SHA-256 hashes, plus signed webhooks with delivery-attempt logs.

## Run locally (Windows)

Use Python 3.11 or newer. Python 3.13 is supported.

```powershell
py -3.13 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and add the Gemini API key. The example uses SQLite so the project starts locally without a database account. To use Neon, replace `DATABASE_URL` with the connection string shown by Neon, using the `postgresql+psycopg2://` scheme and `?sslmode=require`.

| Variable | Purpose | Example |
| --- | --- | --- |
| `GEMINI_API_KEY` | Server-only Gemini credential | `your-key-from-Google-AI-Studio` |
| `GEMINI_MODEL` | Gemini model name used by the server | `gemini-2.5-flash` |
| `DATABASE_URL` | Local SQLite or Neon Postgres connection | `sqlite:///./vocably.db` |

On startup, SQLAlchemy runs `Base.metadata.create_all`; there are no migrations or Alembic files. For Neon, use a URL like:

```text
postgresql+psycopg2://USER:PASSWORD@YOUR-NEON-HOST/DBNAME?sslmode=require
```

Start the site from the `vocably/` project directory:

```powershell
uvicorn app.main:app --reload --reload-dir app --reload-dir api
```

Open <http://127.0.0.1:8000>. The interactive OpenAPI/Swagger docs are at <http://127.0.0.1:8000/docs>.

Create a demo API key for command-line testing (the secret prints once):

```powershell
python scripts/seed.py
```

Or create one in the browser at <http://127.0.0.1:8000/developers>. The page creates the key server-side, displays it once with a copy button, and does not save it to localStorage or send it to Gemini. Webhooks registered in that same browser are also subscribed to events from keys created there.

Run the three small tests:

```powershell
pytest
```

## API authentication and limits

Use either `Authorization: Bearer vb_live_...` or `X-API-Key: vb_live_...`. Every `/api/v1` operation requires a valid key except the intentionally public `GET /api/v1/languages`; `/health` is also public. API keys are limited to 30 requests per minute per key. Browser `/ui/...` operations need no key and are limited in memory to 20 requests per minute per IP. The developer page permits at most three newly created keys per IP per UTC day.

Available scopes:

- `vocabulary:write`
- `quiz:write`
- `sentence:write`
- `words:write`
- `webhooks:manage`

A missing key returns 401, a missing scope returns 403, invalid input returns 422, throttling returns 429 with `Retry-After`, and a Gemini failure returns a friendly 502 response. API errors use `{"error":{"code":"...","message":"...","request_id":"..."}}`.

## Curl examples

Replace `YOUR_API_KEY` with a key created by the developer page or `scripts/seed.py`.

```bash
curl http://127.0.0.1:8000/api/v1/languages

curl -X POST http://127.0.0.1:8000/api/v1/vocabulary/generate \
  -H "Authorization: Bearer YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"target_language":"es","native_language":"en","cefr_level":"A2","topic":"food and cafés","word_count":5}'

curl -X POST http://127.0.0.1:8000/api/v1/quiz/generate \
  -H "X-API-Key: YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"target_language":"en","native_language":"hi","cefr_level":"B1","topic":"travel","question_count":3}'

curl -X POST http://127.0.0.1:8000/api/v1/sentence/check \
  -H "Authorization: Bearer YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"target_language":"fr","native_language":"en","sentence":"Je suis allé au marché hier."}'

curl -X POST http://127.0.0.1:8000/api/v1/words/explain \
  -H "Authorization: Bearer YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"target_language":"es","native_language":"kn","word":"sobremesa","context":"after lunch"}'

curl -X POST http://127.0.0.1:8000/api/v1/decks \
  -H "Authorization: Bearer YOUR_API_KEY" -H "Content-Type: application/json" \
  -d '{"target_language":"ja","native_language":"en","name":"Useful Japanese"}'
```

Other public paths are `POST /api/v1/quiz/evaluate`, `GET|POST /api/v1/decks`, `GET /api/v1/decks/{id}`, `POST|GET /api/v1/keys`, `DELETE /api/v1/keys/{id}`, `POST|GET /api/v1/webhooks`, `DELETE /api/v1/webhooks/{id}`, `GET /api/v1/webhooks/{id}/deliveries`, and `POST /api/v1/webhooks/test-receiver`. See `/docs` for request schemas and examples. API decks and quizzes are owned by the key that created them; browser decks and quizzes are tied to an anonymous, HTTP-only browser cookie.

## Webhooks

Register only HTTPS endpoints on public hosts. Vocably blocks localhost and addresses that resolve to private, local or reserved IP ranges. Events are `vocabulary.generated`, `quiz.generated`, `quiz.evaluated` and `deck.created`. Delivery runs after the response in a background task, retries up to three times with short backoff, and logs each attempt in `webhook_deliveries`.

The request body is compact UTF-8 JSON. The header is `X-Vocably-Signature: t=<unix-seconds>,v1=<hex-hmac>`. The signature is HMAC-SHA256 over the bytes `timestamp + b"." + raw_request_body`. Example receiver verification:

```python
import hashlib
import hmac
import time


def verify_vocably_signature(secret: str, header: str, raw_body: bytes) -> bool:
    try:
        fields = dict(part.strip().split("=", 1) for part in header.split(","))
        timestamp = fields["t"]
        supplied = fields["v1"]
        if abs(int(time.time()) - int(timestamp)) > 300:
            return False  # Reject old/replayed requests.
    except (ValueError, KeyError):
        return False

    signed = timestamp.encode("utf-8") + b"." + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)
```

Read the raw body before parsing JSON, then call the verifier. Keep the signing secret returned during webhook registration; it is not returned by the list endpoint. `POST /api/v1/webhooks/test-receiver` is an authenticated echo endpoint for testing a sample event body.

## Deploy to Vercel

1. Push the `vocably/` folder to a Git repository and import it in Vercel.
2. Add `GEMINI_API_KEY`, `GEMINI_MODEL` and a Neon `DATABASE_URL` in the Vercel project environment settings. Do not commit `.env`.
3. Keep `vercel.json` and `api/index.py` at the project root. Vercel routes requests to the FastAPI ASGI app, and the configuration includes the templates and static files.
4. Deploy, then visit `/`, `/practice`, `/developers` and `/docs` on the deployment URL.

The in-memory UI/API rate limiters are per server process, which is suitable for this compact starter project but not a distributed quota system. Neon is the persistent database; serverless local files are not persistent. Configure your Gemini key only in `.env` locally or in Vercel's environment settings.
