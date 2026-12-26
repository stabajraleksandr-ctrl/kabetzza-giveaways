
import asyncio
import os
from datetime import datetime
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
    await db("""
    CREATE TABLE IF NOT EXISTS winner_drafts (
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        PRIMARY KEY(giveaway_id,user_id)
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
        "После окончания времени список участников придёт "
        "администратору в личные сообщения. Победителей он выбирает вручную.",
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
        member = await bot.get_chat_member(
            data["channel"], (await bot.get_me()).id
        )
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

        finish_text = datetime.fromtimestamp(
            data["finish"], TZ
        ).strftime("%d.%m.%Y %H:%M")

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
        finish = datetime.fromtimestamp(
            g["finish"], TZ
        ).strftime("%d.%m.%Y %H:%M")

        await call.message.answer(
            f"🎁 <b>#{g['id']} {g['title']}</b>\n"
            f"Приз: {g['prize']}\n"
            f"Участников: {count['n']}\n"
            f"Окончание: {finish} МСК\n"
            f"Статус: {g['status']}\n\n"
            f"/end_{g['id']} — завершить вручную\n"
            f"/delete_{g['id']} — удалить розыгрыш",
            parse_mode="HTML"
        )
    await call.answer()


# Удаление розыгрыша. Здесь только /delete_ID.
@router.message(F.text.regexp(r"^/delete_\d+$"))
async def delete_command(message: Message):
    gid = int(message.text.split("_", 1)[1])
    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g or (
        g["owner"] != message.from_user.id
        and message.from_user.id != ADMIN_ID
    ):
        await message.answer("Нет доступа к этому розыгрышу.")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🗑 Да, удалить",
                callback_data=f"gd:yes:{gid}"
            ),
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data=f"gd:no:{gid}"
            )
        ]
    ])

    await message.answer(
        f"⚠️ Удалить розыгрыш #{gid} «{g['title']}»?\n"
        "Будут удалены только данные этого розыгрыша.",
        reply_markup=keyboard
    )


@router.callback_query(F.data.startswith("gd:"))
async def delete_confirm(call: CallbackQuery):
    _, action, raw_gid = call.data.split(":")
    gid = int(raw_gid)

    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g or (
        g["owner"] != call.from_user.id
        and call.from_user.id != ADMIN_ID
    ):
        await call.answer("Нет доступа.", show_alert=True)
        return

    if action == "no":
        await call.message.edit_text("Удаление отменено.")
        await call.answer()
        return

    post_deleted = True
    if g["message_id"]:
        try:
            await bot.delete_message(g["channel"], g["message_id"])
        except Exception as e:
            post_deleted = False
            print("Не удалось удалить пост:", e)

    await db("DELETE FROM participants WHERE giveaway_id=?", (gid,))
    await db("DELETE FROM winners WHERE giveaway_id=?", (gid,))
    await db("DELETE FROM winner_drafts WHERE giveaway_id=?", (gid,))
    await db("DELETE FROM giveaways WHERE id=?", (gid,))

    if post_deleted:
        await call.message.edit_text(f"✅ Розыгрыш #{gid} удалён.")
    else:
        await call.message.edit_text(
            f"✅ Данные розыгрыша #{gid} удалены из базы.\n"
            "⚠️ Пост в канале удалить не удалось."
        )

    await call.answer("Готово!")


# Ручное завершение. Команда /end_ID.
@router.message(F.text.regexp(r"^/end_\d+$"))
async def end_command(message: Message):
    gid = int(message.text.split("_", 1)[1])
    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g or (
        g["owner"] != message.from_user.id
        and message.from_user.id != ADMIN_ID
    ):
        await message.answer("Нет доступа к этому розыгрышу.")
        return

    if g["status"] == "finished":
        await message.answer("Этот розыгрыш уже завершён.")
        return

    if g["status"] == "awaiting_winner":
        await show_candidates(ADMIN_ID, gid, 0)
        await message.answer("Список участников уже отправлен администратору.")
        return

    await finish_giveaway(gid, force=True)
    await message.answer(
        f"✅ Приём заявок в розыгрыше #{gid} закрыт. "
        "Список участников отправлен администратору."
    )


@router.message(Command("pick"))
async def pick_command(message: Message):
    if message.from_user.id != ADMIN_ID or message.chat.type != "private":
        await message.answer(
            "Выбирать победителей может только администратор в личном чате."
        )
        return

    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /pick ID")
        return

    gid = int(parts[1])
    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g:
        await message.answer("Розыгрыш не найден.")
        return

    if g["status"] == "finished":
        await message.answer("Этот розыгрыш уже завершён.")
        return

    if g["status"] == "active":
        if g["finish"] > int(datetime.now(TZ).timestamp()):
            await message.answer(
                "Розыгрыш ещё идёт. Дождись окончания "
                f"или заверши его командой /end_{gid}."
            )
            return
        await finish_giveaway(gid)
        return

    await show_candidates(message, gid, 0)


async def finish_giveaway(gid, force=False):
    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g or g["status"] != "active":
        return

    if not force and g["finish"] > int(datetime.now(TZ).timestamp()):
        return

    await db(
        "UPDATE giveaways SET status='awaiting_winner' WHERE id=?",
        (gid,)
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            f"⏰ Розыгрыш #{gid} завершился!\n"
            "Приём заявок закрыт. Ниже список участников — "
            "выбери победителей кнопками."
        )
        await show_candidates(ADMIN_ID, gid, 0)
    except Exception as e:
        print("Не удалось отправить список администратору:", e)


async def show_candidates(target, gid: int, page: int = 0):
    chat_id = (
        target.chat.id if isinstance(target, Message)
        else int(target)
    )

    if chat_id != ADMIN_ID:
        return

    g = await db(
        "SELECT * FROM giveaways WHERE id=?",
        (gid,), fetch=True, one=True
    )

    if not g or g["status"] != "awaiting_winner":
        await bot.send_message(
            chat_id, "Этот розыгрыш пока нельзя завершить."
        )
        return

    people = await db(
        "SELECT user_id,username FROM participants "
        "WHERE giveaway_id=? ORDER BY user_id LIMIT 1000",
        (gid,), fetch=True
    )

    if not people:
        await bot.send_message(
            chat_id,
            f"В розыгрыше #{gid} нет участников."
        )
        return

    total_pages = max(1, (len(people) + 19) // 20)
    page = max(0, min(page, total_pages - 1))

    selected = await db(
        "SELECT user_id FROM winner_drafts WHERE giveaway_id=?",
        (gid,), fetch=True
    )
    selected_ids = {row["user_id"] for row in selected}

    rows = []
    for person in people[page * 20:(page + 1) * 20]:
        uid = person["user_id"]
        label = ("✅ " if uid in selected_ids else "") + (
            "@" + person["username"] if person["username"]
            else "ID " + str(uid)
        )

        rows.append([InlineKeyboardButton(
            text=label[:60],
            callback_data=f"wt:{gid}:{uid}:{page}"
        )])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(
            text="⬅️",
            callback_data=f"ws:{gid}:{page-1}"
        ))

    nav.append(InlineKeyboardButton(
        text=f"{page+1}/{total_pages}",
        callback_data="noop"
    ))

    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton(
            text="➡️",
            callback_data=f"ws:{gid}:{page+1}"
        ))

    rows.append(nav)

    if len(selected_ids) == g["winners_count"]:
        rows.append([InlineKeyboardButton(
            text="✅ Подтвердить победителей",
            callback_data=f"wc:{gid}"
        )])

    await bot.send_message(
        chat_id,
        f"🎁 <b>{g['title']}</b>\n"
        f"Розыгрыш #{gid}\n"
        f"Выбери {g['winners_count']} победителей.\n"
        f"Отмечено: {len(selected_ids)}/{g['winners_count']}\n"
        f"Участников: {len(people)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "noop")
async def noop_cb(call: CallbackQuery):
    await call.answer()


@router.callback_query(F.data.startswith("ws:"))
async def winner_page(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID or call.message.chat.type != "private":
        await call.answer("Нет доступа.", show_alert=True)
        return

    try:
        _, raw_gid, raw_page = call.data.split(":")
        gid = int(raw_gid)
        page = int(raw_page)
    except (ValueError, TypeError):
        await call.answer("Некорректные данные.", show_alert=True)
        return

    await call.answer()
    await show_candidates(call.message, gid, page)


@router.callback_query(F.data.startswith("wt:"))
async def winner_toggle(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID or call.message.chat.type != "private":
        await call.answer("Нет доступа.", show_alert=True)
        return

    try:
        _, raw_gid, raw_uid, raw_page = call.data.split(":")
        gid = int(raw_gid)
        uid = int(raw_uid)
        page = int(raw_page)
    except (ValueError, TypeError):
        await call.answer("Некорректные данные.", show_alert=True)
        return

    g = await db(
        "SELECT * FROM giveaways WHERE id=? AND status='awaiting_winner'",
        (gid,), fetch=True, one=True
    )

    if not g:
        await call.answer("Розыгрыш уже недоступен.", show_alert=True)
        return

    participant = await db(
        "SELECT user_id FROM participants WHERE giveaway_id=? AND user_id=?",
        (gid, uid), fetch=True, one=True
    )

    if not participant:
        await call.answer("Участник не найден.", show_alert=True)
        return

    selected = await db(
        "SELECT user_id FROM winner_drafts WHERE giveaway_id=?",
        (gid,), fetch=True
    )
    selected_ids = {row["user_id"] for row in selected}

    if uid in selected_ids:
        await db(
            "DELETE FROM winner_drafts WHERE giveaway_id=? AND user_id=?",
            (gid, uid)
        )
        await call.answer("Участник убран из победителей.")
    else:
        if len(selected_ids) >= g["winners_count"]:
            await call.answer(
                f"Можно выбрать только {g['winners_count']} победителей.",
                show_alert=True
            )
            return

        await db(
            "INSERT OR IGNORE INTO winner_drafts(giveaway_id,user_id,username) "
            "SELECT giveaway_id,user_id,username FROM participants "
            "WHERE giveaway_id=? AND user_id=?",
            (gid, uid)
        )
        await call.answer("Участник выбран.")

    await show_candidates(call.message, gid, page)


@router.callback_query(F.data.startswith("wc:"))
async def winner_confirm(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID or call.message.chat.type != "private":
        await call.answer("Нет доступа.", show_alert=True)
        return

    try:
        gid = int(call.data.split(":")[1])
    except (ValueError, IndexError):
        await call.answer("Некорректные данные.", show_alert=True)
        return

    g = await db(
        "SELECT * FROM giveaways WHERE id=? AND status='awaiting_winner'",
        (gid,), fetch=True, one=True
    )

    if not g:
        await call.answer("Этот розыгрыш уже завершён.", show_alert=True)
        return

    selected = await db(
        "SELECT user_id, username FROM winner_drafts WHERE giveaway_id=?",
        (gid,), fetch=True
    )

    if len(selected) != g["winners_count"]:
        await call.answer(
            f"Выбери ровно {g['winners_count']} победителей.",
            show_alert=True
        )
        return

    for winner in selected:
        await db(
            "INSERT INTO winners(giveaway_id,user_id,username) VALUES(?,?,?)",
            (gid, winner["user_id"], winner["username"])
        )

    await db(
        "UPDATE giveaways SET status='finished' WHERE id=?",
        (gid,)
    )

    await db(
        "DELETE FROM winner_drafts WHERE giveaway_id=?",
        (gid,)
    )

    public_text = (
        f"🎉 <b>Розыгрыш завершён!</b>\n\n"
        f"🎁 {g['title']}\n"
        f"🏆 Приз: {g['prize']}\n\n"
        f"Победитель определён! Поздравляем!"
    )

    try:
        if g["message_id"]:
            if g["photo"]:
                await bot.edit_message_caption(
                    chat_id=g["channel"],
                    message_id=g["message_id"],
                    caption=public_text,
                    parse_mode="HTML",
                    reply_markup=None
                )
            else:
                await bot.edit_message_text(
                    chat_id=g["channel"],
                    message_id=g["message_id"],
                    text=public_text,
                    parse_mode="HTML",
                    reply_markup=None
                )
    except Exception as e:
        print("Не удалось обновить пост в канале:", e)

    await call.message.answer(
        f"✅ Победители розыгрыша #{gid} сохранены!\n"
        "В канале опубликовано нейтральное объявление без username и ID."
    )

    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer("Победители подтверждены!")


async def scheduler():
    while True:
        try:
            now = int(datetime.now(TZ).timestamp())

            rows = await db(
                "SELECT id FROM giveaways "
                "WHERE status='active' AND finish<=?",
                (now,), fetch=True
            )

            for row in rows:
                await finish_giveaway(row["id"])

        except Exception as e:
            print("Ошибка автоматического завершения:", e)

        await asyncio.sleep(20)


async def main():
    await init_db()

    print("Бот kabetzza Giveaways запущен.")

    scheduler_task = asyncio.create_task(scheduler())

    try:
        await dp.start_polling(bot)
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass

        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
