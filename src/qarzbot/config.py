from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_url: str
    owner_telegram_id: int
    timezone: str = "Asia/Tashkent"
    reminder_poll_seconds: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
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

