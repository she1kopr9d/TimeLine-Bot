import asyncio
import aiosqlite
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from dotenv import load_dotenv
from datetime import datetime, timedelta, time
import os

# ========== ЗАГРУЗКА ТОКЕНА ==========
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
bot = Bot(token=TOKEN)
dp = Dispatcher()
DB_PATH = "users.db"
user_tasks = {}  # user_id -> asyncio.Task

# ========== FSM ==========
class Form(StatesGroup):
    waiting_for_interval = State()
    waiting_for_timezone = State()
    waiting_for_dayrange = State()
    waiting_for_action = State()

# ========== БАЗА ДАННЫХ ==========
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                interval INTEGER DEFAULT 30,
                last_action TEXT DEFAULT '',
                tz_offset INTEGER DEFAULT 0,
                day_start TEXT DEFAULT '00:00',
                day_end TEXT DEFAULT '23:59'
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT,
                timestamp TEXT
            )
        ''')
        await db.commit()

async def get_user(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT interval, last_action, tz_offset, day_start, day_end FROM users WHERE user_id=?",
            (user_id,)
        ) as cursor:
            return await cursor.fetchone()

async def set_user(user_id, **kwargs):
    fields, values = [], []
    for key, value in kwargs.items():
        fields.append(f"{key}=?")
        values.append(value)
    values.append(user_id)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
        if fields:
            await db.execute(f"UPDATE users SET {', '.join(fields)} WHERE user_id=?", values)
        await db.commit()

async def log_action(user_id, action):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO actions (user_id, action, timestamp) VALUES (?, ?, ?)",
            (user_id, action, datetime.utcnow().isoformat())
        )
        await db.commit()

# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
def local_time(utc_dt: datetime, tz_offset: int) -> datetime:
    return utc_dt + timedelta(hours=tz_offset)

def format_time(dt: datetime) -> str:
    return dt.strftime("%H:%M")

# ========== ОСНОВНАЯ ЛОГИКА ==========
async def reminder_loop(user_id: int):
    last_msg_time = None
    while True:
        row = await get_user(user_id)
        if not row:
            return

        interval, last_action, tz_offset, day_start, day_end = row
        now_local = local_time(datetime.utcnow(), tz_offset)

        start = datetime.combine(now_local.date(), datetime.strptime(day_start, "%H:%M").time())
        end = datetime.combine(now_local.date(), datetime.strptime(day_end, "%H:%M").time())
        if end < start:
            end += timedelta(days=1)

        if start <= now_local <= end:
            if last_msg_time is None or (now_local - last_msg_time).total_seconds() >= interval * 60:
                last_msg_time = now_local
                builder = InlineKeyboardBuilder()
                if last_action:
                    builder.button(text=f"Продолжаю: {last_action}", callback_data="continue_action")
                builder.button(text="Новое действие", callback_data="new_action")
                builder.adjust(1)

                await bot.send_message(
                    chat_id=user_id,
                    text=f"⏰ ({format_time(now_local)}) Что ты сейчас делаешь?",
                    reply_markup=builder.as_markup()
                )

        await asyncio.sleep(5)

async def restart_user_task(user_id):
    task = user_tasks.get(user_id)
    if task and not task.done():
        task.cancel()
    user_tasks[user_id] = asyncio.create_task(reminder_loop(user_id))

# ========== КОМАНДЫ ==========
@dp.message(Command("start"))
async def start_handler(message: types.Message):
    user_id = message.from_user.id
    await set_user(user_id)
    await restart_user_task(user_id)
    await message.answer(
        "👋 Привет! Я буду спрашивать, что ты сейчас делаешь.\n"
        "Команды:\n"
        "🕒 /set_interval — задать интервал\n"
        "🌍 /set_timezone — указать свой часовой пояс (пример: +3, -5)\n"
        "🕘 /set_dayrange — указать начало и конец дня\n"
        "📅 /timeline [DD.MM.YYYY] — таймлайн за день\n"
        "⌚ /time — показать текущее время"
    )

@dp.message(Command("set_interval"))
async def set_interval_handler(message: types.Message, state: FSMContext):
    await message.answer("🕒 Введи интервал в минутах (например, 15):")
    await state.set_state(Form.waiting_for_interval)

@dp.message(Form.waiting_for_interval)
async def interval_input_handler(message: types.Message, state: FSMContext):
    try:
        interval = int(message.text)
        if interval < 1:
            raise ValueError
        await set_user(message.from_user.id, interval=interval)
        await restart_user_task(message.from_user.id)
        await message.answer(f"✅ Интервал установлен на {interval} минут.")
        await state.clear()
    except ValueError:
        await message.answer("⚠️ Введи целое положительное число минут.")

@dp.message(Command("set_timezone"))
async def set_timezone_handler(message: types.Message, state: FSMContext):
    await message.answer("🌍 Введи сдвиг относительно UTC (например, +3 или -5):")
    await state.set_state(Form.waiting_for_timezone)

@dp.message(Form.waiting_for_timezone)
async def timezone_input_handler(message: types.Message, state: FSMContext):
    try:
        offset = int(message.text)
        await set_user(message.from_user.id, tz_offset=offset)
        await message.answer(f"✅ Часовой пояс установлен: UTC{offset:+d}")
        await state.clear()
    except ValueError:
        await message.answer("⚠️ Формат: +3 или -5")

@dp.message(Command("set_dayrange"))
async def set_dayrange_handler(message: types.Message, state: FSMContext):
    await message.answer("🕘 Введи время начала и конца дня (пример: 05:00 02:00):")
    await state.set_state(Form.waiting_for_dayrange)

@dp.message(Form.waiting_for_dayrange)
async def dayrange_input_handler(message: types.Message, state: FSMContext):
    try:
        start_str, end_str = message.text.split()
        start_time = datetime.strptime(start_str, "%H:%M").time()
        end_time = datetime.strptime(end_str, "%H:%M").time()
        await set_user(
            message.from_user.id,
            day_start=start_time.strftime("%H:%M"),
            day_end=end_time.strftime("%H:%M")
        )
        await message.answer(f"✅ День установлен с {start_time.strftime('%H:%M')} до {end_time.strftime('%H:%M')}")
        await state.clear()
    except Exception:
        await message.answer("⚠️ Формат: HH:MM HH:MM (например, 05:00 02:00)")

@dp.message(Command("time"))
async def time_handler(message: types.Message):
    row = await get_user(message.from_user.id)
    if not row:
        await message.answer("Ты ещё не настроен, напиши /start.")
        return
    tz_offset = row[2]
    now_utc = datetime.utcnow()
    now_local = local_time(now_utc, tz_offset)
    await message.answer(
        f"🕓 Системное время (UTC): {format_time(now_utc)}\n"
        f"🕗 Твоё локальное время (UTC{tz_offset:+d}): {format_time(now_local)}"
    )

# ========== ДЕЙСТВИЯ ==========
@dp.callback_query(lambda c: c.data in ["continue_action", "new_action"])
async def callback_handler(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if callback.data == "continue_action":
        row = await get_user(user_id)
        if row and row[1]:
            await log_action(user_id, row[1])
            await callback.message.answer(f"🕓 Продолжаешь: {row[1]}")
        else:
            await callback.message.answer("У тебя пока нет последнего действия. Введи новое.")
    elif callback.data == "new_action":
        await callback.message.answer("✏️ Напиши, что ты сейчас делаешь:")
        await state.set_state(Form.waiting_for_action)
    await callback.answer()

@dp.message(Form.waiting_for_action)
async def save_new_action_handler(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    action = message.text.strip()
    await set_user(user_id, last_action=action)
    await log_action(user_id, action)
    await message.answer(f"✅ Запомнил: {action}")
    await state.clear()

# ========== ТАЙМЛАЙН ==========
@dp.message(Command("timeline"))
async def timeline_handler(message: types.Message):
    user_id = message.from_user.id
    row = await get_user(user_id)
    if not row:
        await message.answer("Сначала напиши /start")
        return

    _, _, tz_offset, _, _ = row  # day_start и day_end не нужны

    parts = message.text.split()
    if len(parts) == 2:
        try:
            date = datetime.strptime(parts[1], "%d.%m.%Y").date()
        except ValueError:
            await message.answer("⚠️ Неверный формат даты. Используй DD.MM.YYYY.")
            return
    else:
        date = local_time(datetime.utcnow(), tz_offset).date()

    # Диапазон дня в UTC
    start_utc = datetime.combine(date, time.min) - timedelta(hours=tz_offset)
    end_utc = datetime.combine(date, time.max) - timedelta(hours=tz_offset)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT action, timestamp FROM actions WHERE user_id=? AND timestamp BETWEEN ? AND ? ORDER BY timestamp ASC",
            (user_id, start_utc.isoformat(), end_utc.isoformat())
        ) as cursor:
            rows = await cursor.fetchall()

    if not rows:
        await message.answer(f"📭 Нет записей за {date.strftime('%d.%m.%Y')}")
        return

    # Формируем таймлайн с объединением повторяющихся действий
    timeline_text = f"📅 Таймлайн за {date.strftime('%d.%m.%Y')} (UTC{tz_offset:+d}):\n\n"

    prev_action = None
    period_start = None
    period_end = None

    for action, timestamp in rows:
        ts = local_time(datetime.fromisoformat(timestamp), tz_offset)
        if action == prev_action:
            period_end = ts
        else:
            if prev_action is not None:
                if (period_end - period_start).total_seconds() < 60:
                    timeline_text += f"{period_start.strftime('%H:%M')} — {prev_action}\n"
                else:
                    timeline_text += f"{period_start.strftime('%H:%M')} — {period_end.strftime('%H:%M')} — {prev_action}\n"
            prev_action = action
            period_start = ts
            period_end = ts

    if prev_action is not None:
        if (period_end - period_start).total_seconds() < 60:
            timeline_text += f"{period_start.strftime('%H:%M')} — {prev_action}\n"
        else:
            timeline_text += f"{period_start.strftime('%H:%M')} — {period_end.strftime('%H:%M')} — {prev_action}\n"

    await message.answer(timeline_text)

# ========== ЗАПУСК ==========
async def main():
    await init_db()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users") as cursor:
            async for (user_id,) in cursor:
                user_tasks[user_id] = asyncio.create_task(reminder_loop(user_id))
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())