import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError
from aiohttp_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError
from aiogram.fsm.storage.memory import MemoryStorage
from config import settings
from handlers import bike, helmet, jacket, suit, glove, boot, photos, start, generate, location, payment, admin

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


class BotSession(AiohttpSession):
    def __init__(self, *, backup=None, **kwargs):
        super().__init__(**kwargs)
        self.alternate = AiohttpSession(proxy=backup, timeout=self.timeout) if backup and backup != self.proxy else None
        self.use_alternate = False

    async def create_session(self):
        if self.use_alternate:
            return await self.alternate.create_session()
        return await super().create_session()

    async def close(self):
        await super().close()
        if self.alternate:
            await self.alternate.close()

    async def make_request(self, bot, method, timeout=None):
        # Keep long transfers separate from short polls and menu requests.
        if timeout is None and method.__api_method__ in {"sendPhoto", "sendMediaGroup", "sendDocument"}:
            timeout = 60
        route = self.use_alternate
        try:
            return await super().make_request(bot, method, timeout=timeout)
        except (TelegramNetworkError, ProxyConnectionError, ProxyError, ProxyTimeoutError) as exc:
            if self.alternate is None:
                raise
            if route == self.use_alternate:
                self.use_alternate = not route
                logging.warning("Switching Telegram route after network failure")
            # A POST may already have reached the chat. Only retry reads or a failed proxy connection before send.
            if not isinstance(exc, ProxyConnectionError) and method.__api_method__ not in {"getUpdates", "getMe"}:
                raise
            return await super().make_request(bot, method, timeout=timeout)


async def main():
    import database as db
    pending = await db.pending_tasks()

    session = BotSession(
        proxy=settings.proxy_tg_url or None, backup=settings.proxy_tg_backup_url, timeout=10,
    )
    bot = Bot(token=settings.bot_token, session=session)

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(start.router)
    dp.include_router(bike.router)
    dp.include_router(location.router)
    dp.include_router(helmet.router)
    dp.include_router(jacket.router)
    dp.include_router(suit.router)
    dp.include_router(glove.router)
    dp.include_router(boot.router)
    dp.include_router(photos.router)
    dp.include_router(generate.router)
    dp.include_router(payment.router)
    dp.include_router(admin.router)

    recovering = []
    for row in pending:
        generate._active_generations.add(row[1])
        recovering.append(asyncio.create_task(generate.recover_generation(bot, row)))
    logging.info("Bot started")
    try:
        await dp.start_polling(bot, polling_timeout=5, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in recovering:
            task.cancel()
        await asyncio.gather(*recovering, return_exceptions=True)
        # Закрываем переиспользуемый HTTP-клиент для kie.ai.
        from kie_ai import close_http_session
        await close_http_session()


if __name__ == "__main__":
    asyncio.run(main())