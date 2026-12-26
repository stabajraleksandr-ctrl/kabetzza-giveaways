from pathlib import Path

p = Path("main.py")
s = p.read_text(encoding="utf-8")

def replace_between(start, end, replacement):
    global s
    a = s.find(start)
    b = s.find(end, a + len(start))
    if a < 0 or b < 0:
        raise SystemExit(f"Не найден блок: {start}")
    s = s[:a] + replacement + "\n\n" + s[b:]

# Таблица временно выбранных победителей
marker = '\n\n\ndef main_kb():'
if "CREATE TABLE IF NOT EXISTS winner_drafts" not in s:
    if marker not in s:
        raise SystemExit("Не найдено место для таблицы winner_drafts")
    s = s.replace(marker, '''
    await db("""
    CREATE TABLE IF NOT EXISTS winner_drafts (
        giveaway_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT,
        PRIMARY KEY(giveaway_id,user_id)
    )
    """)
''' + marker, 1)

# Ручное завершение розыгрыша
replace_between(
    '@router.message(F.text.regexp(r"^/end_\\d+$"))',
    '@router.message(Command("pick"))',
    '''@router.message(F.text.regexp(r"^/end_\\d+$"))
async def end_command(message: Message):
    gid = int(message.text.split("_", 1)[1])
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or (g["owner"] != message.from_user.id and message.from_user.id != ADMIN_ID):
        await message.answer("Нет доступа к этому розыгрышу.")
        return
    if g["status"] == "finished":
        await message.answer("Этот розыгрыш уже завершён.")
        return
    await finish_giveaway(gid, force=True)
    await message.answer(
        f"✅ Приём заявок в розыгрыше #{gid} закрыт.\\\\n"
        f"Теперь выбери победителей командой /pick {gid}"
    )'''
)

# Команда выбора победителей
replace_between(
    '@router.message(Command("pick"))',
    'async def finish_giveaway',
    '''@router.message(Command("pick"))
async def pick_command(message: Message):
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /pick ID")
        return

    gid = int(parts[1])
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)

    if not g or (g["owner"] != message.from_user.id and message.from_user.id != ADMIN_ID):
        await message.answer("Нет доступа к этому розыгрышу.")
        return

    if g["status"] == "finished":
        await message.answer("Этот розыгрыш уже завершён.")
        return

    if g["status"] == "active":
        if g["finish"] > int(datetime.now(TZ).timestamp()):
            await message.answer(
                "Розыгрыш ещё идёт. Сначала дождись окончания "
                f"или заверши его командой /end_{gid}"
            )
            return
        await finish_giveaway(gid)

    await show_candidates(message, gid, 0)'''
)

# Вместо случайного выбора — ожидание ручного выбора
replace_between(
    'async def finish_giveaway',
    'async def scheduler():',
    '''async def finish_giveaway(gid, force=False):
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or g["status"] != "active":
        return

    if not force and g["finish"] > int(datetime.now(TZ).timestamp()):
        return

    await db("UPDATE giveaways SET status='awaiting_winner' WHERE id=?", (gid,))
    try:
        await bot.send_message(
            g["owner"],
            f"⏰ Розыгрыш #{gid} завершился!\\\\n"
            f"Приём заявок закрыт. Выбери победителей: /pick {gid}"
        )
    except Exception as e:
        print("Не удалось уведомить владельца:", e)


async def show_candidates(message: Message, gid: int, page: int = 0):
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or g["status"] != "awaiting_winner":
        await message.answer("Этот розыгрыш пока нельзя завершить.")
        return

    people = await db(
        "SELECT user_id,username FROM participants "
        "WHERE giveaway_id=? ORDER BY user_id LIMIT 1000",
        (gid,), fetch=True
    )

    if not people:
        await message.answer("В розыгрыше нет участников.")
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
            text="⬅️", callback_data=f"ws:{gid}:{page-1}"
        ))
    nav.append(InlineKeyboardButton(
        text=f"{page+1}/{total_pages}", callback_data="noop"
    ))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton(
            text="➡️", callback_data=f"ws:{gid}:{page+1}"
        ))
    rows.append(nav)

    if len(selected_ids) == g["winners_count"]:
        rows.append([InlineKeyboardButton(
            text="✅ Подтвердить победителей",
            callback_data=f"wc:{gid}"
        )])

    await message.answer(
        f"🎁 <b>{g['title']}</b>\\\\n"
        f"Выбери {g['winners_count']} победителей.\\\\n"
        f"Отмечено: {len(selected_ids)}/{g['winners_count']}\\\\n"
        f"Участников: {len(people)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "noop")
async def noop_cb(call: CallbackQuery):
    await call.answer()


@router.callback_query(F.data.startswith("ws:"))
async def winner_page(call: CallbackQuery):
    _, gid, page = call.data.split(":")
    g = await db("SELECT * FROM giveaways WHERE id=?", (int(gid),), fetch=True, one=True)

    if not g or (g["owner"] != call.from_user.id and call.from_user.id != ADMIN_ID):
        await call.answer("Нет доступа.", show_alert=True)
        return

    await show_candidates(call.message, int(gid), int(page))
    await call.answer()


@router.callback_query(F.data.startswith("wt:"))
async def winner_toggle(call: CallbackQuery):
    _, gid, uid, page = call.data.split(":")
    gid, uid, page = int(gid), int(uid), int(page)

    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)
    if not g or g["status"] != "awaiting_winner" or (
        g["owner"] != call.from_user.id and call.from_user.id != ADMIN_ID
    ):
        await call.answer("Нет доступа или розыгрыш уже закрыт.", show_alert=True)
        return

    current = await db(
        "SELECT * FROM winner_drafts WHERE giveaway_id=? AND user_id=?",
        (gid, uid), fetch=True, one=True
    )

    if current:
        await db(
            "DELETE FROM winner_drafts WHERE giveaway_id=? AND user_id=?",
            (gid, uid)
        )
        await call.answer("Участник убран.")
    else:
        count = await db(
            "SELECT COUNT(*) AS n FROM winner_drafts WHERE giveaway_id=?",
            (gid,), fetch=True, one=True
        )
        if count["n"] >= g["winners_count"]:
            await call.answer(
                "Количество победителей уже набрано. Сними одну отметку.",
                show_alert=True
            )
            return

        person = await db(
            "SELECT user_id,username FROM participants "
            "WHERE giveaway_id=? AND user_id=?",
            (gid, uid), fetch=True, one=True
        )
        if not person:
            await call.answer("Участник не найден.", show_alert=True)
            return

        await db(
            "INSERT INTO winner_drafts(giveaway_id,user_id,username) VALUES(?,?,?)",
            (gid, uid, person["username"])
        )
        await call.answer("Участник выбран.")

    await show_candidates(call.message, gid, page)


@router.callback_query(F.data.startswith("wc:"))
async def winner_confirm(call: CallbackQuery):
    gid = int(call.data.split(":")[1])
    g = await db("SELECT * FROM giveaways WHERE id=?", (gid,), fetch=True, one=True)

    if not g or g["status"] != "awaiting_winner" or (
        g["owner"] != call.from_user.id and call.from_user.id != ADMIN_ID
    ):
        await call.answer("Нет доступа или розыгрыш уже завершён.", show_alert=True)
        return

    winners = await db(
        "SELECT user_id,username FROM winner_drafts WHERE giveaway_id=?",
        (gid,), fetch=True
    )

    if len(winners) != g["winners_count"]:
        await call.answer(
            f"Нужно выбрать ровно {g['winners_count']} победителей.",
            show_alert=True
        )
        return

    winner_text = "\\\\n".join(
        f"🏆 @{w['username']}" if w["username"]
        else f"🏆 ID: <code>{w['user_id']}</code>"
        for w in winners
    )

    result = (
        f"🏁 <b>Розыгрыш завершён!</b>\\\\n\\\\n"
        f"🎁 {g['title']}\\\\n"
        f"🏆 Приз: {g['prize']}\\\\n\\\\n"
        f"<b>Победители:</b>\\\\n{winner_text}"
    )

    try:
        await bot.send_message(g["channel"], result, parse_mode="HTML")
        if g["message_id"]:
            await bot.edit_message_reply_markup(
                chat_id=g["channel"],
                message_id=g["message_id"],
                reply_markup=None
            )
    except Exception as e:
        print("Ошибка публикации результата:", e)
        await call.answer(
            "Не удалось опубликовать результат. Проверь права бота в канале.",
            show_alert=True
        )
        return

    for w in winners:
        await db(
            "INSERT INTO winners(giveaway_id,user_id,username) VALUES(?,?,?)",
            (gid, w["user_id"], w["username"])
        )

    await db("UPDATE giveaways SET status='finished' WHERE id=?", (gid,))
    await db("DELETE FROM winner_drafts WHERE giveaway_id=?", (gid,))
    await call.message.answer("✅ Победители подтверждены и опубликованы!")
    await call.answer("Готово!")'''
)

p.write_text(s, encoding="utf-8")
print("main.py обновлён")
