from bot.database import create_tables
from bot.handlers import admin, anons, receiver, sub, user
from bot.misc import BOT_TOKEN, REDIS_URL, commands
from bot.utils.clear_base import cleanup_anonymous_messages_task
