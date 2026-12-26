import asyncio
import os
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiosqlite
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "6350752804"))
USERNAME = os.getenv("BOT_USERNAME", "kabetzzagive_bot")
DB_PATH = os.getenv("DB_PATH", "giveaways.sqlite3")
TZ = ZoneInfo("Europe/Moscow")

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в переменных окружения!")

bot = Bot(TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)


class Create(StatesGroup):
    title = State()
    prize = State()
    description = State()
    channel = State()
    winners = State()
    finish = State()
    photo = State()


async def db(query, args=(), fetch=False, one=False):
    async with aiosqlite.connect(DB_PATH) as con:
        con.row_factory = aiosqlite.Row
        cur = await con.execute(query, args)
        if fetch:
            result = await cur.fetchall()
            return result[0] if one and result else (None if one else result)
        await con.commit()
        return cur.lastrowid


async def init_db():
    await db("""
    CREATE TABLE IF NOT EXISTS giveaways (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL,
        title TEXT NOT NULL,
        prize TEXT NOT NULL,
        description TEXT,
        channel TEXT NOT NULL,
        winners_count INTEGER NOT NULL,
        finish INTEGER NOT NULL,
        photo TEXT,
        message_id INTEGER,
        status TEXT DEFAULT 'active'
    )
    """)
    await db("""
    CREATE TABLE IF NOT EXISTS participants (
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        PRIMARY KEY(giveaway_id,user_id)
    )
    """)
    await db("""
    CREATE TABLE IF NOT EXISTS winners (
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT
    )
    """)


def main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎁 Создать розыгрыш", callback_data="create")],
        [InlineKeyboardButton(text="📋 Мои розыгрыши", callback_data="mine")],
        [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="help")]
    ])


def join_kb(gid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎉 Участвовать",
            url=f"https://t.me/{USERNAME}?start=join_{gid}"
        )]
    ])


def parse_finish(value):
    dt = datetime.strptime(value, "%d.%m.%Y %H:%M")
    return int(dt.replace(tzinfo=TZ).timestamp())


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    args = message.text.split(maxsplit=1)
    if len(args) > 1 and args[1].startswith("join_"):
        try:
            gid = int(args[1][5:])
            await participate(message, gid)
        except ValueError:
            await message.answer("Некорректная ссылка.")
        return

    await message.answer(
        "🎁 <b>kabetzza Giveaways</b>\n\n"
        "Создавай собственные розыгрыши, публикуй их в каналах "
        "и выбирай победителей.\n\n"
        "Выбери действие:",
        reply_markup=main_kb(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "help")
async def help_cb(call: CallbackQuery):
    await call.message.answer(
        "📖 <b>Как пользоваться</b>\n\n"
        "1. Нажми «Создать розыгрыш».\n"
        "2. Заполни информацию о призе.\n"
        "3. Укажи канал, где бот является администратором.\n"
        "4. Укажи число победителей и время окончания.\n"
        "5. Бот опубликует пост с кнопкой участия.\n\n"
        "Для проверки подписки бот должен иметь доступ к участникам канала.",
        parse_mode="HTML"
    )
    await call.answer()


@router.callback_query(F.data == "create")
async def create_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Create.title)
    await call.message.answer("🎁 Напиши название розыгрыша:")
    await call.answer()


@router.message(Create.title)
async def title_step(message: Message, state: FSMContext):
    if len(message.text or "") > 100 or not message.text:
        await message.answer("Название должно быть не длиннее 100 символов.")
        return
    await state.update_data(title=message.text)
    await state.set_state(Create.prize)
    await message.answer("🏆 Какой приз разыгрывается?")


@router.message(Create.prize)
async def prize_step(message: Message, state: FSMContext):
    await state.update_data(prize=message.text or "")
    await state.set_state(Create.description)
    await message.answer("📝 Напиши условия и описание розыгрыша:")


@router.message(Create.description)
async def description_step(message: Message, state: FSMContext):
    await state.update_data(description=message.text or "")
    await state.set_state(Create.channel)
    await message.answer(
        "📢 Укажи канал для публикации и проверки подписки.\n"
        "Например: @mychannel\n\n"
        "Бот должен быть администратором канала."
    )


@router.message(Create.channel)
async def channel_step(message: Message, state: FSMContext):
    channel = (message.text or "").strip()
    if not channel:
        await message.answer("Укажи канал.")
        return
    if not channel.startswith("@") and not channel.startswith("-100"):
        await message.answer("Укажи @username канала или его числовой ID.")
        return
    await state.update_data(channel=channel)
    await state.set_state(Create.winners)
    await message.answer("👑 Сколько будет победителей? Введи число от 1 до 100:")


@router.message(Create.winners)
async def winners_step(message: Message, state: FSMContext):
    try:
        count = int(message.text)
        if not 1 <= count <= 100:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer("Введи число от 1 до 100.")
        return
    await state.update_data(winners=count)
    await state.set_state(Create.finish)
    await message.answer(
        "⏰ Укажи дату окончания по московскому времени.\n"
        "Формат: ДД.ММ.ГГГГ ЧЧ:ММ\n"
        "Например: 31.12.2026 20:00"
    )


@router.message(Create.finish)
async def finish_step(message: Message, state: FSMContext):
    try:
        finish = parse_finish(message.text.strip())
        if finish <= int(datetime.now(TZ).timestamp()):
            raise ValueError
    except Exception:
        await message.answer("Неверная дата или время. Попробуй ещё раз.")
        return
    await state.update_data(finish=finish)
    await state.set_state(Create.photo)
    await message.answer(
        "🖼 Отправь фотографию для поста или напиши «нет»."
    )


@router.message(Create.photo)
async def photo_step(message: Message, state: FSMContext):
    photo = None
    if message.photo:
        photo = message.photo[-1].file_id
    elif (message.text or "").lower().strip() not in ("нет", "no", "-"):
        await message.answer("Отправь фото или напиши «нет».")
        return

    data = await state.get_data()
    try:
        member = await bot.get_chat_member(data["channel"], (await bot.get_me()).id)
        if member.status not in ("administrator", "creator"):
            await message.answer("❌ Сначала сделай бота администратором канала.")
            await state.clear()
            return

        gid = await db(
            """INSERT INTO giveaways
            (owner,title,prize,description,channel,winners_count,finish,photo)
            VALUES (?,?,?,?,?,?,?,?)""",
            (
                message.from_user.id, data["title"], data["prize"],
                data["description"], data["channel"], data["winners"],
                data["finish"], photo
            )
        )

        finish_text = datetime.fromtimestamp(data["finish"], TZ).strftime("%d.%m.%Y %H:%M")
        text = (
            f"🎁 <b>{data['title']}</b>\n\n"
            f"🏆 Приз: {data['prize']}\n\n"
            f"📝 {data['description']}\n\n"
            f"👑 Победителей: {data['winners']}\n"
            f"⏰ Окончание: {finish_text} МСК\n\n"
            f"👇 Нажми кнопку, чтобы участвовать!"
        )

        if photo:
            sent = await bot.send_photo(
                data["channel"], photo, caption=text,
                reply_markup=join_kb(gid), parse_mode="HTML"
            )
        else:
            sent = await bot.send_message(
                data["channel"], text,
                reply_markup=join_kb(gid), parse_mode="HTML"
            )

        await db(
            "UPDATE giveaways SET message_id=? WHERE id=?",
            (sent.message_id, gid)
        )
        await message.answer(
            f"✅ Розыгрыш #{gid} опубликован!\n"
            f"Канал: {data['channel']}",
            reply_markup=main_kb()
        )
    except Exception as e:
        await message.answer(
            "❌ Не удалось опубликовать розыгрыш.\n"
            "Проверь, что бот — администратор канала и имеет право "
            "публиковать сообщения.\n\n"
            f"Ошибка: {str(e)[:300]}"
        )
    finally:
        await state.clear()


async def participate(message: Message, gid: int):
    giveaway = await db(
        "SELECT * FROM giveaways WHERE id=? AND status='active'",
        (gid,), fetch=True, one=True
    )
    if not giveaway:
        await message.answer("Этот розыгрыш не найден или уже завершён.")
        return

    if giveaway["finish"] <= int(datetime.now(TZ).timestamp()):
        await message.answer("Время участия уже закончилось.")
        return

    try:
        member = await bot.get_chat_member(
            giveaway["channel"], message.from_user.id
        )
        if member.status in ("left", "kicked") or (
            member.status == "restricted" and not member.is_member
        ):
            await message.answer(
                f"❌ Для участия подпишись на канал {giveaway['channel']} "
                "и снова нажми кнопку участия."
            )
            return
    except Exception:
        await message.answer(
            "Не удалось проверить подписку. Убедись, что бот имеет "
            "доступ к участникам канала."
        )
        return

    try:
        await db(
            "INSERT INTO participants(giveaway_id,user_id,username) VALUES(?,?,?)",
            (gid, message.from_user.id, message.from_user.username)
        )
        await message.answer("🎉 Ты успешно участвуешь в розыгрыше!")
    except aiosqlite.IntegrityError:
        await message.answer("Ты уже участвуешь в этом розыгрыше.")


@router.callback_query(F.data == "mine")
async def mine_cb(call: CallbackQuery):
    rows = await db(
        "SELECT * FROM giveaways WHERE owner=? ORDER BY id DESC LIMIT 30",
        (call.from_user.id,), fetch=True
    )
    if not rows:
        await call.message.answer("У тебя пока нет розыгрышей.")
        await call.answer()
        return

    for g in rows:
        count = await db(
            "SELECT COUNT(*) AS n FROM participants WHERE giveaway_id=?",
            (g["id"],), fetch=True, one=True
        )
        finish = datetime.fromtimestamp(g["finish"], TZ).strftime("%d.%m.%Y %H:%M")
        await call.message.answer(
            f"🎁 <b>#{g['id']} {g['title']}</b>\n"
            f"Приз: {g['prize']}\n"
            f"Участников: {count['n']}\n"
            f"Окончание: {finish} МСК\n"
            f"Статус: {g['status']}\n\n"
            f"/end_{g['id']} — завершить вручную",
            parse_mode="HTML"
        )
    await call.answer()


@router.message(F.text.regexp(r"^/end_\d+$"))
async def end_command(message: Message):
    gid = int(message.text.split("_", 1)[1])
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or (g["owner"] != message.from_user.id and message.from_user.id != ADMIN_ID):
        await message.answer("Нет доступа к этому розыгрышу.")
        return
    await finish_giveaway(gid)
    await message.answer("Розыгрыш завершён. Результаты опубликованы.")


@router.message(Command("pick"))
async def pick_command(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Команда доступна только главному администратору.")
        return
    parts = message.text.split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /pick ID")
        return
    gid = int(parts[1])
    await finish_giveaway(gid, force=True)
    await message.answer("Выбор победителей выполнен, если розыгрыш существовал.")


async def finish_giveaway(gid, force=False):
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or g["status"] != "active":
        return

    if not force and g["finish"] > int(datetime.now(TZ).timestamp()):
        return

    people = await db(
        "SELECT user_id,username FROM participants WHERE giveaway_id=?",
        (gid,), fetch=True
    )
    random.SystemRandom().shuffle(people)
    winners = people[:g["winners_count"]]

    await db("UPDATE giveaways SET status='finished' WHERE id=?", (gid,))
    for w in winners:
        await db(
            "INSERT INTO winners(giveaway_id,user_id,username) VALUES(?,?,?)",
            (gid, w["user_id"], w["username"])
        )

    if winners:
        winner_text = "\n".join(
            f"🏆 @{w['username']}" if w["username"] else f"🏆 ID: <code>{w['user_id']}</code>"
            for w in winners
        )
    else:
        winner_text = "Участников не оказалось."

    result = (
        f"🏁 <b>Розыгрыш завершён!</b>\n\n"
        f"🎁 {g['title']}\n"
        f"🏆 Приз: {g['prize']}\n\n"
        f"<b>Победители:</b>\n{winner_text}"
    )
    try:
        await bot.send_message(g["channel"], result, parse_mode="HTML")
    except Exception:
        pass

    if g["message_id"]:
        try:
            await bot.edit_message_reply_markup(
                chat_id=g["channel"],
                message_id=g["message_id"],
                reply_markup=None
            )
        except Exception:
            pass

    try:
        await bot.send_message(
            g["owner"],
            f"Розыгрыш #{gid} завершён.\n\n{result}",
            parse_mode="HTML"
        )
    except Exception:
        pass


async def scheduler():
    while True:
        try:
            rows = await db(
                "SELECT id FROM giveaways WHERE status='active' AND finish<=?",
                (int(datetime.now(TZ).timestamp()),), fetch=True
            )
            for row in rows:
                await finish_giveaway(row["id"])
        except Exception as e:
            print("Ошибка планировщика:", e)
        await asyncio.sleep(30)


async def main():
    await init_db()
    asyncio.create_task(scheduler())
    print("kabetzza Giveaways запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
