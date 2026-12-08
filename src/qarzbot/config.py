from dataclasses import dataclass
import os
from pathlib import Path


def load_env_file(path: str | Path = ".env") -> None:
    """Read KEY=VALUE lines from a local .env file into the environment.

    Real environment variables win, so Docker / server settings are never overridden.
    The file is optional and must never be committed (it is in .gitignore).
    """
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_url: str
    owner_telegram_id: int
    timezone: str = "Asia/Tashkent"
    reminder_poll_seconds: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file()
        token = os.environ.get("BOT_TOKEN", "").strip()
        database_url = os.environ.get("DATABASE_URL", "").strip()
        owner_id = os.environ.get("OWNER_TELEGRAM_ID", "").strip()
        if not token:
            raise ValueError("BOT_TOKEN is required")
        if not database_url:
            raise ValueError("DATABASE_URL is required")
        if not owner_id.isdecimal() or int(owner_id) <= 0:
            raise ValueError("OWNER_TELEGRAM_ID must be a positive Telegram user ID")
        return cls(
            bot_token=token,
            database_url=database_url,
            owner_telegram_id=int(owner_id),
            timezone=os.environ.get("TIMEZONE", "Asia/Tashkent"),
            reminder_poll_seconds=max(5, int(os.environ.get("REMINDER_POLL_SECONDS", "60"))),
        )

