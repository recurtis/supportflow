import time
from collections import defaultdict
from typing import Callable, Awaitable, Dict, Any

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject
from config import get_settings


class AntiFloodMiddleware(BaseMiddleware):
    def __init__(self):
        self.last_action: Dict[int, float] = defaultdict(float)
        self.message_counts: Dict[int, list] = defaultdict(list)
        self.settings = get_settings()
        self.admin_ids = set(self.settings.admin_ids)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user_id = self._get_user_id(event)
        if user_id is None:
            return await handler(event, data)

        if user_id in self.admin_ids:
            return await handler(event, data)

        now = time.time()

        if now - self.last_action[user_id] < 0.7:
            if isinstance(event, Message):
                await event.answer("⚠️ Слишком часто! Подожди 0.7 секунды между действиями.")
            elif isinstance(event, CallbackQuery):
                await event.answer("⚠️ Слишком часто! Подожди 0.7 секунды.", show_alert=True)
            return

        self.last_action[user_id] = now

        cutoff = now - 5.0
        self.message_counts[user_id] = [t for t in self.message_counts[user_id] if t > cutoff]

        if len(self.message_counts[user_id]) >= 5:
            if isinstance(event, Message):
                await event.answer("⚠️ Слишком много сообщений! Попробуй через 5 секунд.")
            elif isinstance(event, CallbackQuery):
                await event.answer("⚠️ Слишком много действий! Попробуй через 5 секунд.", show_alert=True)
            return

        self.message_counts[user_id].append(now)

        return await handler(event, data)

    def _get_user_id(self, event: TelegramObject) -> int | None:
        if isinstance(event, Message):
            return event.from_user.id if event.from_user else None
        if isinstance(event, CallbackQuery):
            return event.from_user.id if event.from_user else None
        return None