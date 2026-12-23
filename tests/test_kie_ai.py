import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Import the bot client without a production .env or a live Telegram connection.
with patch.dict(os.environ, DATABASE_URL="postgresql+asyncpg://localhost/test", DATABASE_URL_SYNC="test",
                BOT_TOKEN="dummy", PROXY_AI_URL="", PROXY_TG_URL=""):
    import kie_ai


class TestKieTask(unittest.IsolatedAsyncioTestCase):
    async def test_model_and_reference_order(self):
        client = MagicMock()
        response = client.post.return_value.__aenter__.return_value
        response.status = 200
        response.json = AsyncMock(return_value={"code": 200, "data": {"taskId": "demo"}})
        urls = ["bike", "front", "side", "body", "helmet"]
        with patch.object(kie_ai, "get_http_session", return_value=client):
            self.assertEqual(await kie_ai.create_task(urls, "test", "dummy"), "demo")
        self.assertEqual(client.post.call_args.kwargs["json"], {
            "model": "nano-banana-3",
            "input": {"prompt": "test", "image_input": urls, "aspect_ratio": "1:1", "resolution": "2K"},
        })

    async def test_cached_bike_and_fresh_photos(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import inspect

        self.assertEqual(inspect.signature(kie_ai.poll_until_done).parameters["interval"].default, 2)
        with TemporaryDirectory() as folder, patch.object(kie_ai, "get_http_session"), patch.object(
            kie_ai, "upload_file", new_callable=AsyncMock
        ) as upload:
            bike = Path(folder) / "bike.jpg"
            bike.write_bytes(b"bike")
            items = [(bike, None), ("front", "a"), ("side", "b"), ("body", "c")]
            await kie_ai.upload_files(items, "key")
            await kie_ai.upload_files(items, "key")
            self.assertEqual(upload.await_count, 7)

    async def test_prefetch_selected_bike(self):
        import asyncio
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory

        db = MagicMock()
        db.get_active_account = AsyncMock(return_value=MagicMock(token="test"))
        with TemporaryDirectory() as folder, patch.dict(sys.modules, database=db), patch.object(
            kie_ai, "BASE_DIR", Path(folder)
        ), patch.object(kie_ai, "get_http_session"), patch.object(
            kie_ai, "upload_file", new_callable=AsyncMock, return_value="bike-url"
        ) as upload:
            selected = "bikes/bmw/gs/black.jpg"
            bike = Path(folder) / selected
            bike.parent.mkdir(parents=True)
            bike.write_bytes(b"bike")
            for invalid in ("users/123/photos/front.jpg", "bikes/../users/photo.jpg",
                            "bikes/bmw/gs/gs_silhouette.jpg"):
                kie_ai.prefetch_catalog(invalid)
            self.assertFalse(kie_ai._prefetch_tasks)
            kie_ai.prefetch_catalog(selected)
            kie_ai.prefetch_catalog(selected)
            self.assertEqual(len(kie_ai._prefetch_tasks), 1)
            await asyncio.gather(*kie_ai._prefetch_tasks.values())
            upload.assert_awaited_once()
            self.assertEqual(await kie_ai.upload_catalog(None, bike, "test"), "bike-url")
            upload.assert_awaited_once()

    async def test_only_failed_slot_retries(self):
        import asyncio
        from collections import Counter
        calls = Counter()
        async def send(session, path, key, name):
            calls[name] += 1
            if name == "side" and calls[name] == 1:
                raise asyncio.TimeoutError()
            return name
        names = ["front", "side", "body"]
        with patch.object(kie_ai, "get_http_session"), patch.object(kie_ai, "upload_file", send), patch.object(
            kie_ai.asyncio, "sleep", new_callable=AsyncMock
        ):
            self.assertEqual(await kie_ai.upload_files([(n, n) for n in names], "key"), names)
            self.assertEqual(calls, {"front": 1, "side": 2, "body": 1})

    async def test_poll_network_error_reuses_paid_task(self):
        import asyncio
        client = MagicMock()
        response = client.get.return_value.__aenter__.return_value
        response.status = 200
        response.json = AsyncMock(side_effect=[asyncio.TimeoutError(), {"data": {
            "state": "success", "resultJson": '{"resultUrls":["demo"]}'}}])
        with patch.object(kie_ai, "get_http_session", return_value=client):
            self.assertEqual(await kie_ai.poll_until_done("same", "dummy", interval=0), ["demo"])
        self.assertEqual([c.kwargs["params"]["taskId"] for c in client.get.call_args_list], ["same", "same"])
        client.post.assert_not_called()
