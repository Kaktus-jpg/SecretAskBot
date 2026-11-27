import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import DefaultKeyBuilder
from aiogram.fsm.storage.redis import RedisStorage

from redis import asyncio as aioredis
from redis.exceptions import (
    AuthenticationError,
    RedisError,
)
from redis.exceptions import (
    ConnectionError as RedisConnectionError,
)
from redis.exceptions import (
    TimeoutError as RedisTimeoutError,
)


from bot import (
    BOT_TOKEN,
    REDIS_URL,
    admin,
    anons,
    cleanup_anonymous_messages_task,
    commands,
    create_tables,
    receiver,
    sub,
    user,
)

logger = logging.getLogger("bot.entrypoint")


class StartupError(RuntimeError):
    """Ошибка запуска с сообщением, безопасным для вывода в лог."""


def configure_logger() -> None:
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s - %(levelname)s - %(name)s - %(message)s"
            )
        )
        logger.addHandler(handler)


def create_dispatcher(redis: aioredis.Redis) -> Dispatcher:
    storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(with_destiny=True))
    dp = Dispatcher(storage=storage)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    dp.include_routers(anons, receiver, user, admin, sub)
    return dp


async def main() -> None:
    if not REDIS_URL:
        raise StartupError("Задайте REDIS_URL перед запуском бота.")

    try:
        redis_client = aioredis.Redis.from_url(
            REDIS_URL,
            decode_responses=True,
        )
    except ValueError:
        raise StartupError(
            "Некорректный REDIS_URL. Проверьте схему, порт и номер БД."
        ) from None

    async with redis_client as redis:
        try:
            if not await asyncio.wait_for(redis.ping(), timeout=5):
                raise StartupError("Redis не подтвердил готовность: PING не вернул OK.")
        except AuthenticationError:
            raise StartupError(
                "Redis отклонил учётные данные. Проверьте REDIS_URL."
            ) from None
        except (asyncio.TimeoutError, RedisTimeoutError):
            raise StartupError(
                "Redis не ответил на проверку PING за 5 секунд."
            ) from None
        except RedisConnectionError:
            raise StartupError(
                "Не удалось подключиться к Redis. Проверьте адрес и порт."
            ) from None
        except RedisError as exc:
            raise StartupError(
                f"Ошибка Redis при PING: {type(exc).__name__}."
            ) from None

        # После успешного PING, но всё ещё внутри контекста Redis.
        async with Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) as bot:
            await create_tables()
            await bot.set_my_commands(commands=commands)

            dp = create_dispatcher(redis)

            logger.info("Redis доступен. Запускаю polling.")

            cleanup_task = asyncio.create_task(
                cleanup_anonymous_messages_task(),
                name="cleanup_anonymous_messages"
            )

        try:
            await dp.start_polling(bot, close_bot_session=False)
        finally:
            # При выключении бота останавливаем бесконечный цикл очистки.
            cleanup_task.cancel()

            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass

    logger.info("Бот остановлен.")


async def on_startup(dispatcher: Dispatcher):
    logger.info("Bot starting up...")


async def on_shutdown(dispatcher: Dispatcher):
    logger.info("Bot shutting down...")


def run() -> None:
    configure_logger()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Запуск прерван пользователем.")
    except StartupError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from None
    except Exception:
        logger.exception("Бот завершился с ошибкой.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    run()