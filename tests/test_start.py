import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

with patch.dict(os.environ, DATABASE_URL="postgresql+asyncpg://localhost/test",
                DATABASE_URL_SYNC="test", BOT_TOKEN="dummy", PROXY_AI_URL="", PROXY_TG_URL=""):
    from handlers import start
    from models import Base
    from states import OnboardingStates


class StartTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        engine = create_async_engine(f"sqlite+aiosqlite:///{Path(folder.name) / 'test.db'}")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sessions = patch.object(start.db, "SessionLocal", async_sessionmaker(engine, expire_on_commit=False))
        sessions.start()
        self.addCleanup(sessions.stop)
        self.message = AsyncMock(spec=Message)
        self.message.answer = AsyncMock()
        self.message.bot = AsyncMock()
        self.message.from_user = type("Sender", (), {"id": 123, "full_name": "Test"})
        self.state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=123, user_id=123))
        self.addCleanup(start._config_msg_ids.pop, 123, None)

    async def test_duplicate_start_and_restart(self):
        async def signup():
            await start.cmd_start(self.message, self.state)
        await asyncio.gather(signup(), signup())
        self.message.answer.assert_awaited_once()
        await self.state.clear()
        await signup()
        self.assertEqual(await self.state.get_state(), OnboardingStates.waiting_policy.state)
        self.assertEqual(self.message.answer.await_count, 2)
        await self.state.clear()
        query = AsyncMock()
        query.from_user = self.message.from_user
        with patch.object(start, "_show_bikes") as show:
            await start.policy_agreed(query, self.state)
            await start.policy_agreed(query, self.state)
            show.assert_awaited_once()
        await signup()
        self.assertIn("На баланс начислено ⭐️ <b>10</b> генераций", self.message.answer.await_args.args[0])
        await signup()
        self.assertEqual(self.message.answer.await_count, 5)
        user = await start.db.get_user_by_tg_id(123)
        self.assertEqual((user.balance, user.signup_step), (10, "done"))

    async def test_concurrent_insert_and_existing_balance(self):
        results = await asyncio.gather(*(start.db.get_or_create_user(123) for _ in range(3)))
        self.assertEqual(sum(created for _, created in results), 1)
        await start.db.decrement_balance(123)
        user, created = await start.db.get_or_create_user(123)
        self.assertFalse(created)
        self.assertEqual(user.balance, 9)

    async def test_failure_does_not_block_retry(self):
        with patch.object(start, "_start_once", side_effect=[RuntimeError(), None]) as run:
            with self.assertRaises(RuntimeError):
                await start.cmd_start(self.message, self.state)
            await start.cmd_start(self.message, self.state)
            self.assertEqual(run.await_count, 2)


class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_switch_route_without_duplicate_send(self):
        from aiogram.client.session.aiohttp import AiohttpSession
        from aiogram.exceptions import TelegramNetworkError
        from aiogram.methods import GetUpdates, SendMessage
        from bot import BotSession
        client = BotSession(backup="socks5://127.0.0.1:11111")
        self.addAsyncCleanup(client.close)
        for method, expected in [(GetUpdates(), 2), (SendMessage(chat_id=1, text="demo"), 1)]:
            failure = TelegramNetworkError(method=method, message="test")
            with patch.object(AiohttpSession, "make_request", AsyncMock(side_effect=[failure, []])) as send:
                if expected == 2:
                    self.assertEqual(await client.make_request(None, method), [])
                else:
                    with self.assertRaises(TelegramNetworkError):
                        await client.make_request(None, method)
                self.assertEqual(send.await_count, expected)
                self.assertEqual(client.use_alternate, expected == 2)


class UnlimitedRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_resume_without_new_task_or_charge(self):
        from handlers import generate
        from config import settings
        bot = AsyncMock()
        with patch.object(settings, "unlimited_demo", True), patch(
            "kie_ai.finish_task", AsyncMock(return_value=Path("result.jpg"))
        ) as finish, patch("kie_ai.create_task", AsyncMock()) as create, patch.object(
            start.db, "decrement_balance", AsyncMock()
        ) as charge, patch.object(start.db, "update_generation_status", AsyncMock()) as status:
            await generate.recover_generation(bot, (12, 123, "existing", "test"))
            finish.assert_awaited_once_with(12, 123, "existing", "test")
            bot.send_photo.assert_awaited_once()
            status.assert_awaited_once_with(12, "success")
            create.assert_not_awaited()
            charge.assert_not_awaited()

    async def test_unlimited_blocks_old_checkout(self):
        from handlers import payment
        from config import settings
        with patch.object(settings, "unlimited_demo", True):
            query = AsyncMock()
            await payment.on_pre_checkout(query)
            self.assertFalse(query.answer.await_args.kwargs["ok"])
