import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


class Settings:
    def __init__(self):
        self.bot_token: str = os.getenv("BOT_TOKEN", "")
        self.admin_ids: List[int] = self._parse_int_list(os.getenv("ADMIN_IDS", ""))
        self.log_chat_id: int = int(os.getenv("LOG_CHAT_ID", "0"))
        self.support_topic_id: Optional[int] = self._parse_int(os.getenv("SUPPORT_TOPIC_ID"))
        self.log_topic_id: Optional[int] = self._parse_int(os.getenv("LOG_TOPIC_ID"))
        self.shift_channel_id: int = int(os.getenv("SHIFT_CHANNEL_ID", "0"))
        self.db_path: str = os.getenv("DB_PATH", "data/bot.db")
        self.categories: str = os.getenv("CATEGORIES", "техподдержка,жалоба,другое")

    def _parse_int_list(self, value: str) -> List[int]:
        if not value:
            return []
        return [int(x.strip()) for x in value.split(",") if x.strip()]

    def _parse_int(self, value: Optional[str]) -> Optional[int]:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except ValueError:
            return None

    @property
    def categories_list(self) -> List[str]:
        return [c.strip() for c in self.categories.split(",") if c.strip()]

    @property
    def db_path_obj(self) -> Path:
        path = Path(self.db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()