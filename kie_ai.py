import asyncio
import base64
import json
import logging
import mimetypes
import time
from io import BytesIO
from pathlib import Path
from typing import Optional

import aiohttp
from PIL import Image
from config import settings


logger = logging.getLogger(__name__)

API_UPLOAD = "https://kieai.redpandaai.co/api/file-base64-upload"
API_CREATE = "https://api.kie.ai/api/v1/jobs/createTask"
API_STATUS = "https://api.kie.ai/api/v1/jobs/recordInfo"
API_CREDIT = "https://api.kie.ai/api/v1/chat/credit"

PROXY = settings.proxy_ai_url or None
BASE_DIR = Path(settings.media_dir)


# ---------------------------------------------------------------------------
# HTTP-сессия (singleton, переиспользуется на весь lifetime бота)
# ---------------------------------------------------------------------------

_http_session: aiohttp.ClientSession | None = None


def get_http_session() -> aiohttp.ClientSession:
    """Лениво создаёт ClientSession и переиспользует его.
    Создание ClientSession синхронно — race-condition-safe в одном event loop."""
    global _http_session
    if _http_session is None or _http_session.closed:
        timeout = aiohttp.ClientTimeout(total=120, connect=30)
        _http_session = aiohttp.ClientSession(timeout=timeout)
    return _http_session


async def close_http_session() -> None:
    """Закрыть HTTP-сессию (вызывается при shutdown бота)."""
    global _http_session
    if _http_session is not None and not _http_session.closed:
        await _http_session.close()
        _http_session = None


# ---------------------------------------------------------------------------
# Загрузка файлов
# ---------------------------------------------------------------------------

async def get_account_credits(api_key: str) -> int | None:
    """Запрашивает остаток кредитов аккаунта KIE.ai. None — если не удалось."""
    s = get_http_session()
    try:
        async with s.get(
            API_CREDIT,
            proxy=PROXY,
            headers={"Authorization": f"Bearer {api_key}"},
        ) as resp:
            data = await resp.json()
        if data.get("code") == 200:
            return data.get("data")
    except Exception as exc:
        logger.warning("Credit check failed: %s", exc)
    return None


async def upload_file(
    session: aiohttp.ClientSession,
    path: str | Path,
    api_key: str,
    file_name: str | None = None,
) -> str:
    path = Path(path)
    upload_name = file_name or path.name

    mime, _ = mimetypes.guess_type(path)
    mime = mime or "image/jpeg"

    data_url = f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"
    logger.info(
        "Uploading %s as '%s' (%.1f MB as base64)...",
        path.name, upload_name, len(data_url) / 1024 / 1024,
    )

    async with session.post(
        API_UPLOAD,
        proxy=PROXY,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "base64Data": data_url,
            "uploadPath": "bikemebot/uploads",
            "fileName": upload_name,
        },
    ) as resp:
        data = await resp.json()
        if not data.get("success") or data.get("code") != 200:
            raise RuntimeError(f"Upload failed [{upload_name}]: {data}")
        url = data["data"]["downloadUrl"]
        logger.info("Uploaded '%s' → %s", upload_name, url)
        return url


async def upload_files(
    items: list[...],
    api_key: str,
) -> list[str]:
    s = get_http_session()
    tasks = [
        upload_file(s, path, api_key, name)
        for path, name in (
            (i if isinstance(i, tuple) else (i, None)) for i in items
        )
    ]
    return await asyncio.gather(*tasks)


# ---------------------------------------------------------------------------
# Запуск задачи
# ---------------------------------------------------------------------------

class InsufficientCreditsError(Exception):
    pass


class ContentPolicyError(Exception):
    pass


def _save_result(path: Path, data: bytes) -> None:
    # Nano Banana 3 can return PNG even for the same resolution and aspect ratio.
    if data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 9_500_000:
        with Image.open(BytesIO(data)) as image:
            image.convert("RGB").save(path, format="JPEG", quality=94, subsampling=0)
    else:
        path.write_bytes(data)


async def create_task(
    image_urls: list[str],
    prompt: str,
    api_key: str,
    aspect_ratio: str = "1:1",
    resolution: str = "2K",
) -> str:
    s = get_http_session()
    async with s.post(
        API_CREATE,
        proxy=PROXY,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        json={
            "model": "nano-banana-3",
            "input": {
                "prompt": prompt,
                "image_input": image_urls,
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
            },
        },
    ) as resp:
        data = await resp.json()
        logger.info("CreateTask response: %s", data)
        if data.get("code") == 402:
            raise InsufficientCreditsError()
        if resp.status != 200 or data.get("code") != 200:
            raise RuntimeError(f"CreateTask failed: {data}")
        task_id = data["data"]["taskId"]
        logger.info("Task created: %s", task_id)
        return task_id


# ---------------------------------------------------------------------------
# Поллинг
# ---------------------------------------------------------------------------

# Максимум ждём результат генерации; дальше считаем задачу зависшей,
# иначе поллинг крутится вечно и держит юзера в _active_generations до рестарта.
POLL_TIMEOUT_SECONDS = 15 * 60


async def poll_until_done(
    task_id: str,
    api_key: str,
    interval: int = 10,
    timeout: float = POLL_TIMEOUT_SECONDS,
) -> list[str]:
    s = get_http_session()
    deadline = time.monotonic() + timeout
    while True:
        async with s.get(
            API_STATUS,
            proxy=PROXY,
            headers={"Authorization": f"Bearer {api_key}"},
            params={"taskId": task_id},
        ) as resp:
            data = await resp.json()

        state = (data.get("data") or {}).get("state", "unknown")
        logger.info("State: %s", state)

        if state in ("waiting", "queuing", "generating"):
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"Generation timed out after {int(timeout)}s "
                    f"(task {task_id}, last state: {state})"
                )
            await asyncio.sleep(interval)
            continue
        if state == "fail":
            fail_msg = (data.get("data") or {}).get("failMsg", "")
            if "filtered out" in fail_msg or "Prohibited Use policy" in fail_msg:
                raise ContentPolicyError()
            raise RuntimeError(f"Generation failed: {fail_msg}")
        if state == "success":
            result_json = json.loads(
                (data.get("data") or {}).get("resultJson") or "{}"
            )
            urls = result_json.get("resultUrls") or []
            if not urls:
                raise RuntimeError("No resultUrls in response")
            return urls

        raise RuntimeError(f"Unexpected state: {state}")


# ---------------------------------------------------------------------------
# Основная функция генерации для бота
# ---------------------------------------------------------------------------

async def generate_for_user(
    generation_id: int,
    tg_id: int,
    api_key: str,
    bike_file_path: str | Path,
    helmet_file_path: Optional[str | Path] = None,
    jacket_file_path: Optional[str | Path] = None,
    suit_file_path: Optional[str | Path] = None,
    glove_file_path: Optional[str | Path] = None,
    boot_file_path: Optional[str | Path] = None,
    prompt: str = "",
    aspect_ratio: str = "1:1",
    resolution: str = "2K",
) -> Path:
    from database import get_user_by_tg_id

    user = await get_user_by_tg_id(tg_id)
    if user is None or user.photoset is None:
        raise ValueError(f"Пользователь tg_id={tg_id} не найден или нет фотосета")

    ts = int(time.time())
    user_dir = BASE_DIR / "users" / str(tg_id)

    # Image order matters for face retention. Empirically, putting the bike
    # FIRST (as the base scene) and the person photos AFTER preserves facial
    # identity and body proportions better than the person-first ordering.
    # Images: 1 = bike, 2-4 = person, 5+ = gear.
    # NOTE: must stay in sync with build_image_index() in prompts.py.
    items: list[tuple[str | Path, str | None]] = [
        (bike_file_path, None),                                              # Image 1
        (BASE_DIR / user.photoset.front_photo, f"{tg_id}_front_{ts}.jpg"),   # Image 2
        (BASE_DIR / user.photoset.side_photo, f"{tg_id}_side_{ts}.jpg"),     # Image 3
        (BASE_DIR / user.photoset.body_photo, f"{tg_id}_body_{ts}.jpg"),     # Image 4
    ]
    if helmet_file_path:
        items.append((helmet_file_path, None))
    # jacket and suit are mutually exclusive — keep image order in sync
    # with build_image_index() in prompts.py
    if jacket_file_path:
        items.append((jacket_file_path, None))
    elif suit_file_path:
        items.append((suit_file_path, None))
    if glove_file_path:
        items.append((glove_file_path, None))
    if boot_file_path:
        items.append((boot_file_path, None))

    logger.info(
        "generate_for_user generation_id=%s tg_id=%s: uploading %d files...",
        generation_id, tg_id, len(items),
    )

    image_urls = await upload_files(items, api_key=api_key)
    task_id = await create_task(image_urls, prompt, api_key, aspect_ratio, resolution)
    result_urls = await poll_until_done(task_id, api_key=api_key)

    output_dir = user_dir / "results"
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"result_{generation_id}.jpg"

    s = get_http_session()
    async with s.get(result_urls[0], proxy=PROXY) as resp:
        resp.raise_for_status()
        await asyncio.to_thread(_save_result, out_path, await resp.read())

    logger.info("Generation %s saved to %s", generation_id, out_path)
    return out_path