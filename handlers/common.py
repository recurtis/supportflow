from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext

from database.db import get_db
from keyboards.main import (
    get_start_keyboard,
    get_shift_keyboard,
    get_stock_keyboard,
)
from config import get_settings


router = Router(name="common")


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    db = await get_db()
    await db.upsert_user(
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name,
        message.from_user.last_name,
    )
    await message.answer(
        "👋 Привет! Я бот поддержки SupportFlow.\n\n"
        "Выбери действие:",
        reply_markup=get_start_keyboard(),
    )


@router.callback_query(F.data == "ticket:cancel")
async def cancel_ticket_creation(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "❌ Создание заявки отменено.",
        reply_markup=get_start_keyboard(),
    )


@router.message(Command("shift"))
async def cmd_shift(message: Message):
    settings = get_settings()
    db = await get_db()

    if message.from_user.id not in settings.admin_ids and not await db.is_staff(message.from_user.id):
        await message.answer("⛔ У тебя нет прав для этой команды.")
        return

    active_shift = await db.get_active_shift(message.from_user.id)
    await message.answer(
        "🕐 Управление сменами",
        reply_markup=get_shift_keyboard(active_shift is not None),
    )


@router.callback_query(F.data == "shift:start")
async def shift_start(callback: CallbackQuery):
    db = await get_db()
    active = await db.get_active_shift(callback.from_user.id)
    if active:
        await callback.answer("⛔ У тебя уже есть активная смена!", show_alert=True)
        return

    shift_id = await db.start_shift(callback.from_user.id)
    await callback.message.edit_text(
        f"✅ Смена #{shift_id} начата в {callback.message.date.strftime('%H:%M:%S')}",
        reply_markup=get_shift_keyboard(True),
    )


@router.callback_query(F.data == "shift:end")
async def shift_end(callback: CallbackQuery):
    db = await get_db()
    result = await db.end_shift(callback.from_user.id)
    if not result:
        await callback.answer("⛔ Нет активной смены!", show_alert=True)
        return

    shift_id, duration = result
    hours = duration // 3600
    minutes = (duration % 3600) // 60
    seconds = duration % 60
    duration_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    settings = get_settings()
    try:
        await callback.bot.send_message(
            settings.shift_channel_id,
            f"🕐 Смена #{shift_id} завершена\n"
            f"👤 {callback.from_user.full_name} (@{callback.from_user.username or 'нет'})\n"
            f"⏱ Длительность: {duration_str}",
        )
    except Exception:
        pass

    await callback.message.edit_text(
        f"✅ Смена #{shift_id} завершена\n⏱ Длительность: {duration_str}",
        reply_markup=get_shift_keyboard(False),
    )


@router.callback_query(F.data == "shift:stats")
async def shift_stats(callback: CallbackQuery):
    db = await get_db()
    shifts = await db.get_shifts_last_days(7)

    if not shifts:
        await callback.message.edit_text(
            "📊 За последние 7 дней смен не было.",
            reply_markup=get_shift_keyboard(False),
        )
        return

    lines = ["📊 Статистика смен за 7 дней:\n"]
    total_seconds = 0
    for shift in shifts:
        dur = shift["duration_seconds"] or 0
        total_seconds += dur
        h = dur // 3600
        m = (dur % 3600) // 60
        s = dur % 60
        name = shift["first_name"] or shift["username"] or f"ID:{shift['user_id']}"
        lines.append(f"• {name}: {h:02d}:{m:02d}:{s:02d}")

    th = total_seconds // 3600
    tm = (total_seconds % 3600) // 60
    ts = total_seconds % 60
    lines.append(f"\n🕐 Всего: {th:02d}:{tm:02d}:{ts:02d}")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=get_shift_keyboard(False),
    )


@router.message(Command("stock"))
async def cmd_stock(message: Message):
    settings = get_settings()
    db = await get_db()

    if message.from_user.id not in settings.admin_ids and not await db.is_staff(message.from_user.id):
        await message.answer("⛔ У тебя нет прав для этой команды.")
        return

    await message.answer(
        "📦 Управление складом",
        reply_markup=get_stock_keyboard(),
    )