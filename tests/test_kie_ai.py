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
