from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from database.db import get_db
from keyboards.main import (
    get_stock_keyboard,
    get_stock_item_keyboard,
    get_confirm_keyboard,
    get_cancel_keyboard,
)
from config import get_settings


router = Router(name="stock")


class StockAddFSM(StatesGroup):
    entering_name = State()
    entering_quantity = State()


class StockRemoveFSM(StatesGroup):
    selecting_item = State()
    entering_quantity = State()


class StockAddToItemFSM(StatesGroup):
    entering_quantity = State()


class StockRemoveFromItemFSM(StatesGroup):
    entering_quantity = State()


@router.callback_query(F.data == "stock:list")
async def stock_list(callback: CallbackQuery):
    db = await get_db()
    items = await db.get_all_stock()

    if not items:
        await callback.message.edit_text(
            "📦 Склад пуст.",
            reply_markup=get_stock_keyboard(),
        )
        return

    lines = ["📦 <b>Склад:</b>\n"]
    for item in items:
        lines.append(f"• <b>{item['name'].capitalize()}</b>: {item['quantity']} шт.")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=get_stock_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "stock:add")
async def stock_add_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(StockAddFSM.entering_name)
    await callback.message.edit_text(
        "➕ Добавление товара\n\nВведи название товара:",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.message(StockAddFSM.entering_name)
async def stock_add_name(message: Message, state: FSMContext):
    name = message.text.strip().lower()
    if not name:
        await message.answer("⛔ Название не может быть пустым. Попробуй ещё раз:")
        return

    db = await get_db()
    existing = await db.get_stock(name)
    if existing:
        await message.answer(
            f"⚠️ Товар '{name.capitalize()}' уже есть на складе ({existing['quantity']} шт.).\n"
            f"Хочешь добавить к нему?",
            reply_markup=get_confirm_keyboard("add_existing", existing["id"]),
        )
        await state.update_data(item_id=existing["id"], name=name)
        return

    await state.update_data(name=name)
    await state.set_state(StockAddFSM.entering_quantity)
    await message.answer(
        f"➕ Товар: <b>{name.capitalize()}</b>\n\nВведи количество:",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.callback_query(F.data.startswith("confirm:add_existing:"))
async def stock_confirm_add_existing(callback: CallbackQuery, state: FSMContext):
    item_id = int(callback.data.split(":")[2])
    await state.update_data(item_id=item_id)
    await state.set_state(StockAddToItemFSM.entering_quantity)
    item = await (await get_db()).get_stock(str(item_id))
    name = item["name"] if item else "товар"
    await callback.message.edit_text(
        f"➕ Добавление к существующему: <b>{name.capitalize()}</b>\n\nВведи количество:",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.message(StockAddFSM.entering_quantity)
async def stock_add_quantity(message: Message, state: FSMContext):
    try:
        quantity = int(message.text.strip())
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await message.answer("⛔ Количество должно быть положительным числом. Попробуй ещё раз:")
        return

    data = await state.get_data()
    name = data["name"]
    db = await get_db()

    await db.add_stock_item(name, quantity, message.from_user.id)

    await message.answer(
        f"✅ Товар <b>{name.capitalize()}</b> добавлен: {quantity} шт.",
        parse_mode="HTML",
        reply_markup=get_stock_keyboard(),
    )
    await state.clear()


@router.message(StockAddToItemFSM.entering_quantity)
async def stock_add_to_item_quantity(message: Message, state: FSMContext):
    try:
        quantity = int(message.text.strip())
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await message.answer("⛔ Количество должно быть положительным числом. Попробуй ещё раз:")
        return

    data = await state.get_data()
    item_id = data["item_id"]
    db = await get_db()

    item = await db.get_stock(str(item_id))
    if not item:
        await message.answer("⛔ Товар не найден!")
        await state.clear()
        return

    await db.add_stock_item(item["name"], quantity, message.from_user.id)

    await message.answer(
        f"✅ К товару <b>{item['name'].capitalize()}</b> добавлено: {quantity} шт.",
        parse_mode="HTML",
        reply_markup=get_stock_keyboard(),
    )
    await state.clear()


@router.callback_query(F.data == "stock:remove")
async def stock_remove_start(callback: CallbackQuery, state: FSMContext):
    db = await get_db()
    items = await db.get_all_stock()

    if not items:
        await callback.message.edit_text(
            "📦 Склад пуст, нечего списывать.",
            reply_markup=get_stock_keyboard(),
        )
        return

    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    for item in items:
        builder.button(
            text=f"{item['name'].capitalize()} ({item['quantity']} шт.)",
            callback_data=f"stock:select_remove:{item['id']}",
        )
    builder.button(text="❌ Отмена", callback_data="stock:cancel")
    builder.adjust(1)

    await state.set_state(StockRemoveFSM.selecting_item)
    await callback.message.edit_text(
        "➖ Списание товара\n\nВыбери товар:",
        reply_markup=builder.as_markup(),
    )


@router.callback_query(F.data.startswith("stock:select_remove:"), StockRemoveFSM.selecting_item)
async def stock_remove_select(callback: CallbackQuery, state: FSMContext):
    item_id = int(callback.data.split(":")[2])
    db = await get_db()
    item = await db.get_stock(str(item_id))

    if not item:
        await callback.answer("⛔ Товар не найден!", show_alert=True)
        return

    if item["quantity"] <= 0:
        await callback.answer("⛔ Товар уже закончился!", show_alert=True)
        return

    await state.update_data(item_id=item_id, max_qty=item["quantity"])
    await state.set_state(StockRemoveFSM.entering_quantity)
    await callback.message.edit_text(
        f"➖ Списание: <b>{item['name'].capitalize()}</b> (в наличии: {item['quantity']} шт.)\n\n"
        f"Введи количество для списания:",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.message(StockRemoveFSM.entering_quantity)
async def stock_remove_quantity(message: Message, state: FSMContext):
    try:
        quantity = int(message.text.strip())
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await message.answer("⛔ Количество должно быть положительным числом. Попробуй ещё раз:")
        return

    data = await state.get_data()
    item_id = data["item_id"]
    max_qty = data["max_qty"]

    if quantity > max_qty:
        await message.answer(f"⛔ Нельзя списать больше, чем есть! Максимум: {max_qty}. Попробуй ещё раз:")
        return

    db = await get_db()
    try:
        await db.remove_stock_item(str(item_id), quantity, message.from_user.id)
    except ValueError as e:
        await message.answer(f"⛔ {e}")
        return

    item = await db.get_stock(str(item_id))
    await message.answer(
        f"✅ Списано <b>{quantity}</b> шт. товара <b>{item['name'].capitalize()}</b>.\n"
        f"Осталось: {item['quantity']} шт.",
        parse_mode="HTML",
        reply_markup=get_stock_keyboard(),
    )
    await state.clear()


@router.callback_query(F.data.startswith("stock:add_to:"))
async def stock_add_to_item(callback: CallbackQuery, state: FSMContext):
    item_id = int(callback.data.split(":")[2])
    db = await get_db()
    item = await db.get_stock(str(item_id))

    if not item:
        await callback.answer("⛔ Товар не найден!", show_alert=True)
        return

    await state.update_data(item_id=item_id)
    await state.set_state(StockAddToItemFSM.entering_quantity)
    await callback.message.edit_text(
        f"➕ Добавление к: <b>{item['name'].capitalize()}</b> (сейчас: {item['quantity']} шт.)\n\n"
        f"Введи количество:",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.callback_query(F.data.startswith("stock:remove_from:"))
async def stock_remove_from_item(callback: CallbackQuery, state: FSMContext):
    item_id = int(callback.data.split(":")[2])
    db = await get_db()
    item = await db.get_stock(str(item_id))

    if not item:
        await callback.answer("⛔ Товар не найден!", show_alert=True)
        return

    if item["quantity"] <= 0:
        await callback.answer("⛔ Товар уже закончился!", show_alert=True)
        return

    await state.update_data(item_id=item_id, max_qty=item["quantity"])
    await state.set_state(StockRemoveFromItemFSM.entering_quantity)
    await callback.message.edit_text(
        f"➖ Списание из: <b>{item['name'].capitalize()}</b> (в наличии: {item['quantity']} шт.)\n\n"
        f"Введи количество:",
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard("stock"),
    )


@router.message(StockRemoveFromItemFSM.entering_quantity)
async def stock_remove_from_item_quantity(message: Message, state: FSMContext):
    try:
        quantity = int(message.text.strip())
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await message.answer("⛔ Количество должно быть положительным числом. Попробуй ещё раз:")
        return

    data = await state.get_data()
    item_id = data["item_id"]
    max_qty = data["max_qty"]

    if quantity > max_qty:
        await message.answer(f"⛔ Нельзя списать больше, чем есть! Максимум: {max_qty}. Попробуй ещё раз:")
        return

    db = await get_db()
    try:
        await db.remove_stock_item(str(item_id), quantity, message.from_user.id)
    except ValueError as e:
        await message.answer(f"⛔ {e}")
        return

    item = await db.get_stock(str(item_id))
    await message.answer(
        f"✅ Списано <b>{quantity}</b> шт. товара <b>{item['name'].capitalize()}</b>.\n"
        f"Осталось: {item['quantity']} шт.",
        parse_mode="HTML",
        reply_markup=get_stock_keyboard(),
    )
    await state.clear()


@router.callback_query(F.data.startswith("stock:log_item:"))
async def stock_log_item(callback: CallbackQuery):
    item_id = int(callback.data.split(":")[2])
    db = await get_db()
    logs = await db.get_stock_log(item_id, limit=20)
    item = await db.get_stock(str(item_id))

    if not item:
        await callback.answer("⛔ Товар не найден!", show_alert=True)
        return

    if not logs:
        await callback.message.edit_text(
            f"📋 История изменений для <b>{item['name'].capitalize()}</b> пуста.",
            parse_mode="HTML",
            reply_markup=get_stock_item_keyboard(item_id),
        )
        return

    lines = [f"📋 <b>История: {item['name'].capitalize()}</b> (текущее: {item['quantity']} шт.)\n"]
    for log in logs:
        action_emoji = "➕" if log["action"] == "add" else "➖"
        name = log["first_name"] or log["username"] or f"ID:{log['user_id']}"
        lines.append(
            f"{action_emoji} {name}: {log['quantity_change']:+d} шт. "
            f"({log['quantity_before']} → {log['quantity_after']}) "
            f"({log['created_at']})"
        )

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=get_stock_item_keyboard(item_id),
    )


@router.callback_query(F.data == "stock:log")
async def stock_log_all(callback: CallbackQuery):
    db = await get_db()
    logs = await db.get_stock_log(limit=30)

    if not logs:
        await callback.message.edit_text(
            "📋 История изменений пуста.",
            reply_markup=get_stock_keyboard(),
        )
        return

    lines = ["📋 <b>История изменений склада (последние 30):</b>\n"]
    for log in logs:
        action_emoji = "➕" if log["action"] == "add" else "➖"
        name = log["first_name"] or log["username"] or f"ID:{log['user_id']}"
        lines.append(
            f"{action_emoji} <b>{log['stock_name'].capitalize()}</b>: {name} — "
            f"{log['quantity_change']:+d} шт. "
            f"({log['quantity_before']} → {log['quantity_after']})"
        )

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=get_stock_keyboard(),
    )


@router.callback_query(F.data == "stock:cancel")
async def stock_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "❌ Действие отменено.",
        reply_markup=get_stock_keyboard(),
    )


@router.callback_query(F.data.startswith("confirm:cancel:"))
async def confirm_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "❌ Действие отменено.",
        reply_markup=get_stock_keyboard(),
    )