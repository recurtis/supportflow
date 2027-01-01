from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest

from database.db import get_db
from keyboards.main import (
    get_start_keyboard,
    get_categories_keyboard,
    get_ticket_actions_keyboard,
    get_ticket_log_keyboard,
    get_cancel_keyboard,
)
from config import get_settings


router = Router(name="tickets")


class TicketCreateFSM(StatesGroup):
    choosing_category = State()
    entering_description = State()


class TicketReplyFSM(StatesGroup):
    entering_reply = State()


@router.callback_query(F.data == "ticket:create")
async def ticket_create_start(callback: CallbackQuery, state: FSMContext):
    db = await get_db()
    open_count = await db.count_open_tickets(callback.from_user.id)
    if open_count >= 2:
        await callback.answer("⛔ У тебя уже 2 открытые заявки. Закрой одну перед созданием новой.", show_alert=True)
        return

    await state.set_state(TicketCreateFSM.choosing_category)
    await callback.message.edit_text(
        "📝 Создание заявки\n\nВыбери категорию:",
        reply_markup=get_categories_keyboard(),
    )


@router.callback_query(F.data.startswith("ticket:cat:"), TicketCreateFSM.choosing_category)
async def ticket_category_chosen(callback: CallbackQuery, state: FSMContext):
    category = callback.data.split(":")[2]
    await state.update_data(category=category)
    await state.set_state(TicketCreateFSM.entering_description)
    await callback.message.edit_text(
        f"📝 Категория: {category.capitalize()}\n\n"
        f"Напиши описание проблемы (максимум 2000 символов):",
        reply_markup=get_cancel_keyboard("ticket"),
    )


@router.message(TicketCreateFSM.entering_description)
async def ticket_description_entered(message: Message, state: FSMContext):
    if len(message.text) > 2000:
        await message.answer("⛔ Описание слишком длинное! Максимум 2000 символов. Попробуй ещё раз:")
        return

    data = await state.get_data()
    category = data["category"]
    db = await get_db()

    ticket_id = await db.create_ticket(message.from_user.id, category, message.text)
    ticket = await db.get_ticket(ticket_id)

    await state.clear()

    settings = get_settings()
    user = message.from_user
    log_text = (
        f"🆕 <b>Новая заявка #{ticket_id}</b>\n"
        f"👤 {user.full_name} (@{user.username or 'нет'})\n"
        f"🏷 Категория: {category.capitalize()}\n"
        f"📝 {message.text}"
    )

    try:
        sent = await message.bot.send_message(
            settings.log_chat_id,
            log_text,
            reply_markup=get_ticket_log_keyboard(ticket_id),
            message_thread_id=settings.log_topic_id,
            parse_mode="HTML",
        )
        await db.update_ticket_log_info(ticket_id, sent.message_id, settings.log_chat_id)
    except Exception as e:
        await message.answer(f"⚠️ Заявка создана, но не удалось отправить в лог-чат: {e}")

    await message.answer(
        f"✅ Заявка #{ticket_id} создана!\n"
        f"Категория: {category.capitalize()}\n"
        f"Ожидай ответа от поддержки.",
        reply_markup=get_start_keyboard(),
    )


@router.callback_query(F.data == "ticket:my")
async def ticket_my(callback: CallbackQuery):
    db = await get_db()
    tickets = await db.get_user_tickets(callback.from_user.id)

    if not tickets:
        try:
            await callback.message.edit_text(
                "📋 У тебя пока нет заявок.",
                reply_markup=get_start_keyboard(),
            )
        except TelegramBadRequest:
            pass
        return

    lines = ["📋 <b>Твои заявки:</b>\n"]
    for t in tickets:
        status_emoji = {"open": "🟢", "in_progress": "🟡", "closed": "🔴"}.get(t["status"], "⚪")
        lines.append(
            f"{status_emoji} <b>#{t['id']}</b> | {t['category'].capitalize()} | {t['status']}\n"
            f"   {t['description'][:100]}{'...' if len(t['description']) > 100 else ''}"
        )

    try:
        await callback.message.edit_text(
            "\n\n".join(lines),
            reply_markup=get_start_keyboard(),
            parse_mode="HTML",
        )
    except TelegramBadRequest:
        # Message not modified (double click) - just acknowledge
        pass


@router.callback_query(F.data.startswith("ticket:take:"))
async def ticket_take(callback: CallbackQuery):
    ticket_id = int(callback.data.split(":")[2])
    db = await get_db()

    settings = get_settings()
    if callback.from_user.id not in settings.admin_ids and not await db.is_staff(callback.from_user.id):
        await callback.answer("⛔ Только сотрудники могут брать заявки!", show_alert=True)
        return

    success = await db.assign_ticket(ticket_id, callback.from_user.id)
    if not success:
        await callback.answer("⛔ Заявка уже взята или закрыта!", show_alert=True)
        return

    ticket = await db.get_ticket(ticket_id)
    await db.add_ticket_message(
        ticket_id, callback.from_user.id,
        f"🔧 Заявку взял в работу {callback.from_user.full_name}",
        is_from_staff=True,
    )

    try:
        await callback.bot.edit_message_reply_markup(
            chat_id=settings.log_chat_id,
            message_id=ticket["log_message_id"],
            reply_markup=get_ticket_log_keyboard(ticket_id, status=ticket["status"]),
        )
    except Exception:
        pass

    await callback.answer("✅ Заявка взята в работу!")
    await callback.message.edit_text(
        f"✅ Заявка #{ticket_id} теперь в работе у {callback.from_user.full_name}",
        reply_markup=get_ticket_log_keyboard(ticket_id, status=ticket["status"]),
    )


@router.callback_query(F.data.startswith("ticket:reply:"))
async def ticket_reply_start(callback: CallbackQuery, state: FSMContext):
    ticket_id = int(callback.data.split(":")[2])
    db = await get_db()

    settings = get_settings()
    if callback.from_user.id not in settings.admin_ids and not await db.is_staff(callback.from_user.id):
        await callback.answer("⛔ Только сотрудники могут отвечать!", show_alert=True)
        return

    ticket = await db.get_ticket(ticket_id)
    if not ticket or ticket["status"] == "closed":
        await callback.answer("⛔ Заявка не найдена или закрыта!", show_alert=True)
        return

    await state.set_state(TicketReplyFSM.entering_reply)
    await state.update_data(ticket_id=ticket_id)
    await callback.message.edit_text(
        f"💬 Ответ на заявку #{ticket_id}\n\nНапиши свой ответ:",
        reply_markup=get_cancel_keyboard("ticket"),
    )


@router.message(TicketReplyFSM.entering_reply)
async def ticket_reply_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    ticket_id = data["ticket_id"]
    db = await get_db()

    ticket = await db.get_ticket(ticket_id)
    if not ticket or ticket["status"] == "closed":
        await message.answer("⛔ Заявка не найдена или закрыта!")
        await state.clear()
        return

    await db.add_ticket_message(
        ticket_id, message.from_user.id, message.text, is_from_staff=True
    )

    settings = get_settings()
    reply_text = f"💬 <b>Ответ поддержки:</b>\n{message.text}"

    try:
        await message.bot.send_message(
            ticket["user_id"],
            reply_text,
            parse_mode="HTML",
        )
    except TelegramForbiddenError:
        await message.answer("⚠️ Не удалось отправить ответ пользователю (бот заблокирован).")
    except Exception as e:
        await message.answer(f"⚠️ Ошибка отправки: {e}")

    await message.answer(
        "✅ Ответ отправлен пользователю! Тикет остаётся открытым.",
        reply_markup=get_ticket_actions_keyboard(ticket_id, is_staff=True, status=ticket["status"]),
    )
    await state.clear()


@router.callback_query(F.data.startswith("ticket:close:"))
async def ticket_close_staff(callback: CallbackQuery):
    ticket_id = int(callback.data.split(":")[2])
    await close_ticket_common(callback, ticket_id, is_staff=True)


@router.callback_query(F.data.startswith("ticket:close_user:"))
async def ticket_close_user(callback: CallbackQuery):
    ticket_id = int(callback.data.split(":")[2])
    await close_ticket_common(callback, ticket_id, is_staff=False)


async def close_ticket_common(callback: CallbackQuery, ticket_id: int, is_staff: bool):
    db = await get_db()
    ticket = await db.get_ticket(ticket_id)

    if not ticket:
        await callback.answer("⛔ Заявка не найдена!", show_alert=True)
        return

    if not is_staff and ticket["user_id"] != callback.from_user.id:
        await callback.answer("⛔ Это не твоя заявка!", show_alert=True)
        return

    if ticket["status"] == "closed":
        await callback.answer("⛔ Заявка уже закрыта!", show_alert=True)
        return

    success = await db.close_ticket(ticket_id)
    if not success:
        await callback.answer("⛔ Не удалось закрыть заявку!", show_alert=True)
        return

    messages = await db.get_ticket_messages(ticket_id)
    transcript_lines = [f"📄 <b>Транскрипт заявки #{ticket_id}</b>\n"]
    for msg in messages:
        role = "👨‍💻 Поддержка" if msg["is_from_staff"] else "👤 Пользователь"
        name = msg["first_name"] or msg["username"] or f"ID:{msg['user_id']}"
        transcript_lines.append(f"{role} ({name}):\n{msg['message_text']}\n")

    transcript = "\n".join(transcript_lines)

    settings = get_settings()
    try:
        await callback.bot.send_message(
            settings.log_chat_id,
            transcript,
            message_thread_id=settings.log_topic_id,
            parse_mode="HTML",
        )
    except Exception:
        pass

    # Уведомляем пользователя просто о закрытии, без транскрипта
    try:
        await callback.bot.send_message(
            ticket["user_id"],
            f"✅ Заявка #{ticket_id} закрыта.",
            parse_mode="HTML",
        )
    except TelegramForbiddenError:
        pass
    except Exception:
        pass

    try:
        await callback.bot.edit_message_reply_markup(
            chat_id=settings.log_chat_id,
            message_id=ticket["log_message_id"],
            reply_markup=None,
        )
    except Exception:
        pass

    keyboard = get_start_keyboard() if not is_staff else get_ticket_log_keyboard(ticket_id)
    await callback.message.edit_text(
        f"✅ Заявка #{ticket_id} закрыта. Транскрипт отправлен в лог-чат.",
        reply_markup=keyboard,
    )