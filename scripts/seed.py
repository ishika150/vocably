"""Create a local demo API key and print its secret once."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.security import API_SCOPES, create_api_key  # noqa: E402


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        token, record = create_api_key(
            db,
            "Vocably demo key",
            list(API_SCOPES),
        )
    print("API key (shown once; copy it now):")
    print(token)
    print(f"Key id: {record.id}")
    print("The database stores only the SHA-256 hash. Keep this key out of source control.")


if __name__ == "__main__":
    main()
