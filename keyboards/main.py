from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import get_settings


def get_start_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📝 Создать заявку", callback_data="ticket:create")
    builder.button(text="📋 Мои заявки", callback_data="ticket:my")
    builder.adjust(1)
    return builder.as_markup()


def get_categories_keyboard() -> InlineKeyboardMarkup:
    settings = get_settings()
    builder = InlineKeyboardBuilder()
    for cat in settings.categories_list:
        builder.button(text=cat.capitalize(), callback_data=f"ticket:cat:{cat}")
    builder.button(text="❌ Отмена", callback_data="ticket:cancel")
    builder.adjust(1)
    return builder.as_markup()


def get_ticket_actions_keyboard(ticket_id: int, is_staff: bool = False, status: str = "open") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if is_staff:
        if status == "open":
            builder.button(text="🔧 Взять в работу", callback_data=f"ticket:take:{ticket_id}")
        # Для in_progress и open показываем "Ответить"
        if status in ("open", "in_progress"):
            builder.button(text="💬 Ответить", callback_data=f"ticket:reply:{ticket_id}")
        if status in ("open", "in_progress"):
            builder.button(text="✅ Закрыть", callback_data=f"ticket:close:{ticket_id}")
    else:
        if status in ("open", "in_progress"):
            builder.button(text="❌ Закрыть заявку", callback_data=f"ticket:close_user:{ticket_id}")
    builder.adjust(2 if is_staff else 1)
    return builder.as_markup()


def get_ticket_log_keyboard(ticket_id: int, status: str = "open") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if status == "open":
        builder.button(text="🔧 Взять в работу", callback_data=f"ticket:take:{ticket_id}")
    if status in ("open", "in_progress"):
        builder.button(text="💬 Ответить", callback_data=f"ticket:reply:{ticket_id}")
        builder.button(text="✅ Закрыть", callback_data=f"ticket:close:{ticket_id}")
    builder.adjust(2)
    return builder.as_markup()


def get_shift_keyboard(has_active: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_active:
        builder.button(text="🔴 Завершить смену", callback_data="shift:end")
        builder.button(text="📊 Статистика за 7 дней", callback_data="shift:stats")
    else:
        builder.button(text="🟢 Начать смену", callback_data="shift:start")
        builder.button(text="📊 Статистика за 7 дней", callback_data="shift:stats")
    builder.adjust(1)
    return builder.as_markup()


def get_stock_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📦 Просмотреть склад", callback_data="stock:list")
    builder.button(text="➕ Добавить товар", callback_data="stock:add")
    builder.button(text="➖ Списать товар", callback_data="stock:remove")
    builder.button(text="📋 История изменений", callback_data="stock:log")
    builder.adjust(2)
    return builder.as_markup()


def get_stock_item_keyboard(stock_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Добавить", callback_data=f"stock:add_to:{stock_id}")
    builder.button(text="➖ Списать", callback_data=f"stock:remove_from:{stock_id}")
    builder.button(text="📋 История", callback_data=f"stock:log_item:{stock_id}")
    builder.button(text="🔙 Назад", callback_data="stock:list")
    builder.adjust(2)
    return builder.as_markup()


def get_confirm_keyboard(action: str, item_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да", callback_data=f"confirm:{action}:{item_id}")
    builder.button(text="❌ Нет", callback_data=f"confirm:cancel:{item_id}")
    builder.adjust(2)
    return builder.as_markup()


def get_cancel_keyboard(callback_prefix: str = "cancel") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Отмена", callback_data=f"{callback_prefix}:cancel")
    return builder.as_markup()