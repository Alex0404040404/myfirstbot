"""
Telegram-бот: Цитаты
"""
import asyncio
import logging
import os
import random
import aiosqlite
from aiogram.client.default import DefaultBotProperties
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv
load_dotenv()

# ──────────────────────────────────────────────
# НАСТРОЙКИ  (можно задать через env или прямо здесь)
# ──────────────────────────────────────────────
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
ADMIN_ID: int = int(os.getenv("ADMIN_ID", "0")) # user_id администратора
DB_PATH: str = "quotes.db"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# БАЗА ДАННЫХ
# ──────────────────────────────────────────────
async def init_db() -> None:
    """Создаёт таблицы, если их нет."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS quotes (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL
            )
            """
        )
        # seen_quotes: какие цитаты уже видел каждый пользователь
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS seen_quotes (
                user_id  INTEGER NOT NULL,
                quote_id INTEGER NOT NULL,
                PRIMARY KEY (user_id, quote_id)
            )
            """
        )
        await db.commit()


async def db_add_quote(text: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("INSERT INTO quotes (text) VALUES (?)", (text,))
        await db.commit()
        return cursor.lastrowid


async def db_delete_quote(quote_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM quotes WHERE id = ?", (quote_id,))
        await db.commit()
        return cursor.rowcount > 0


async def db_get_all_quotes() -> list[tuple[int, str]]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT id, text FROM quotes ORDER BY id") as cur:
            return await cur.fetchall()


async def db_get_random_unseen(user_id: int) -> tuple[int, str] | None:
    """Возвращает случайную цитату, которую пользователь ещё не видел."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT id, text FROM quotes
            WHERE id NOT IN (
                SELECT quote_id FROM seen_quotes WHERE user_id = ?
            )
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()

    if not rows:
        return None
    return random.choice(rows)


async def db_mark_seen(user_id: int, quote_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO seen_quotes (user_id, quote_id) VALUES (?, ?)",
            (user_id, quote_id),
        )
        await db.commit()


async def db_reset_seen(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM seen_quotes WHERE user_id = ?", (user_id,))
        await db.commit()


async def db_quotes_count() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM quotes") as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


# ──────────────────────────────────────────────
# FSM — состояния для добавления/удаления цитат
# ──────────────────────────────────────────────
class AdminStates(StatesGroup):
    waiting_for_quote_text = State()
    waiting_for_delete_id = State()


# ──────────────────────────────────────────────
# КЛАВИАТУРЫ
# ──────────────────────────────────────────────
def admin_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Добавить цитату", callback_data="admin_add"),
                InlineKeyboardButton(text="🗑 Удалить цитату", callback_data="admin_delete"),
            ],
            [InlineKeyboardButton(text="📋 Все цитаты", callback_data="admin_list")],
        ]
    )


def user_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✨ Получить цитату для улыбки", callback_data="user_quote")],
            [InlineKeyboardButton(text="🔄 Сбросить счётчик", callback_data="user_reset")],
        ]
    )


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]]
    )


# ──────────────────────────────────────────────
# РОУТЕР
# ──────────────────────────────────────────────
router = Router()


# ── /start ────────────────────────────────────
@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user_id = message.from_user.id

    if user_id == ADMIN_ID:
        total = await db_quotes_count()
        await message.answer(
            f"👋 Привет, Администратор!\n\n"
            f"Ты можешь управлять базой цитат.\n"
            f"Всего цитат: <b>{total}</b>",
            parse_mode="HTML",
            reply_markup=admin_main_kb(),
        )
    else:
        total = await db_quotes_count()
        await message.answer(
            f"👋 Привет, Радость Моя! Я бот с цитатами для твоей улыбки.\n\n"
            f"В базе <b>{total}</b> цитат. "
            f"Нажми кнопку, чтобы получить следующую 👇",
            parse_mode="HTML",
            reply_markup=user_main_kb(),
        )


# ── /reset (команда для сброса счётчика) ──────
@router.message(Command("reset"))
async def cmd_reset(message: Message) -> None:
    await db_reset_seen(message.from_user.id)
    await message.answer(
        "🔄 Счётчик сброшен! Все цитаты снова доступны.",
        reply_markup=user_main_kb(),
    )


# ─────────────────────────────────────────────
# CALLBACKS — ПОЛЬЗОВАТЕЛЬ
# ─────────────────────────────────────────────
@router.callback_query(F.data == "user_quote")
async def cb_user_quote(call: CallbackQuery) -> None:
    await call.answer()
    user_id = call.from_user.id
    quote = await db_get_random_unseen(user_id)

    if quote is None:
        total = await db_quotes_count()
        if total == 0:
            await call.message.answer("😔 В базе пока нет цитат. Заходи позже!")
        else:
            await call.message.answer(
                "🎉 Ты прочитал все цитаты!\n"
                "Нажми «Сбросить счётчик», чтобы начать заново.",
                reply_markup=user_main_kb(),
            )
        return

    quote_id, text = quote
    await db_mark_seen(user_id, quote_id)
    await call.message.answer(
        f"💬 <i>{text}</i>",
        parse_mode="HTML",
        reply_markup=user_main_kb(),
    )


@router.callback_query(F.data == "user_reset")
async def cb_user_reset(call: CallbackQuery) -> None:
    await call.answer()
    await db_reset_seen(call.from_user.id)
    await call.message.answer(
        "🔄 Счётчик сброшен! Все цитаты снова доступны.",
        reply_markup=user_main_kb(),
    )


# ─────────────────────────────────────────────
# CALLBACKS — АДМИНИСТРАТОР
# ─────────────────────────────────────────────
@router.callback_query(F.data == "admin_add")
async def cb_admin_add(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(AdminStates.waiting_for_quote_text)
    await call.message.answer(
        "✏️ Введи текст новой цитаты:",
        reply_markup=cancel_kb(),
    )


@router.message(AdminStates.waiting_for_quote_text)
async def process_quote_text(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Пожалуйста, отправь текст цитаты (не файл/стикер):")
        return
    text = message.text.strip()
    if not text:
        await message.answer("Текст не может быть пустым. Попробуй ещё раз:")
        return

    new_id = await db_add_quote(text)
    await state.clear()
    await message.answer(
        f"✅ Цитата добавлена (ID: <b>{new_id}</b>):\n\n💬 <i>{text}</i>",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )


@router.callback_query(F.data == "admin_delete")
async def cb_admin_delete(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    quotes = await db_get_all_quotes()
    if not quotes:
        await call.message.answer("📭 База цитат пуста.", reply_markup=admin_main_kb())
        return

    lines = [f"<b>{qid}</b>. {text[:60]}{'…' if len(text) > 60 else ''}" for qid, text in quotes]
    await state.set_state(AdminStates.waiting_for_delete_id)
    await call.message.answer(
        "Текущие цитаты:\n\n" + "\n".join(lines) + "\n\nВведи <b>ID</b> цитаты для удаления:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )


@router.message(AdminStates.waiting_for_delete_id)
async def process_delete_id(message: Message, state: FSMContext) -> None:
    if not message.text or not message.text.strip().isdigit():
        await message.answer("Введи числовой ID цитаты:")
        return

    quote_id = int(message.text.strip())
    deleted = await db_delete_quote(quote_id)
    await state.clear()

    if deleted:
        await message.answer(
            f"🗑 Цитата <b>#{quote_id}</b> удалена.",
            parse_mode="HTML",
            reply_markup=admin_main_kb(),
        )
    else:
        await message.answer(
            f"❌ Цитата с ID <b>{quote_id}</b> не найдена.",
            parse_mode="HTML",
            reply_markup=admin_main_kb(),
        )


@router.callback_query(F.data == "admin_list")
async def cb_admin_list(call: CallbackQuery) -> None:
    await call.answer()
    quotes = await db_get_all_quotes()
    if not quotes:
        await call.message.answer("📭 База цитат пуста.", reply_markup=admin_main_kb())
        return

    lines = [f"<b>{qid}</b>. {text}" for qid, text in quotes]
    chunk: list[str] = []
    for line in lines:
        test = "\n\n".join(chunk + [line])
        if chunk and len(test) > 3500:
            await call.message.answer("\n\n".join(chunk))
            chunk = [line]
        else:
            chunk.append(line)
    if chunk:
        await call.message.answer(
            "\n\n".join(chunk),
            parse_mode="HTML",
            reply_markup=admin_main_kb(),
        )


# ── Отмена FSM ────────────────────────────────
@router.callback_query(F.data == "cancel")
async def cb_cancel(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.clear()
    user_id = call.from_user.id
    kb = admin_main_kb() if user_id == ADMIN_ID else user_main_kb()
    await call.message.answer("❌ Действие отменено.", reply_markup=kb)


# ──────────────────────────────────────────────
# ТОЧКА ВХОДА
# ──────────────────────────────────────────────
async def main() -> None:
    await init_db()

    import ssl
    import aiohttp
    from aiogram.client.session.aiohttp import AiohttpSession

    connector = aiohttp.TCPConnector(ssl=ssl.create_default_context(), use_dns_cache=False)
    session = AiohttpSession()
    session._connector = connector  # type: ignore

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode="HTML"),
        session=session,
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    logger.info("Бот запущен. ADMIN_ID=%s", ADMIN_ID)
    await dp.start_polling(bot, allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    asyncio.run(main())
