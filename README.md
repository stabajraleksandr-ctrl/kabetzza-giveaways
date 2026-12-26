# kabetzza Giveaways

Telegram-бот для создания и проведения розыгрышей.

## Запуск

Python 3.11+
pip install -r requirements.txt
python main.py

## Переменные окружения

BOT_TOKEN — токен BotFather
ADMIN_ID — Telegram ID главного администратора
BOT_USERNAME — username бота без @
DB_PATH — путь к SQLite базе

Бот должен быть администратором канала с правом публикации сообщений.
Для проверки подписки ему нужен доступ к участникам канала.

Время окончания задаётся по московскому времени.
