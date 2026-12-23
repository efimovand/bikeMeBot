import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import time
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from typing import Optional
from uuid import uuid4
from weakref import WeakValueDictionary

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


# KIE temporary files live for 24 hours. Keep only URLs in this worker.
CATALOG_TTL = 12 * 3600
CATALOG_LIMIT = 512
_catalog_urls: OrderedDict[tuple, tuple[float, str]] = OrderedDict()
_catalog_locks: WeakValueDictionary[tuple, asyncio.Lock] = WeakValueDictionary()


async def upload_catalog(session, path, api_key):
    path = Path(path)
    stat = path.stat()
    key = (
        hashlib.sha256(api_key.encode()).digest(),
        path.resolve(),
        stat.st_ino,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
    )
    # Concurrent requests for the same product share the first successful upload.
    async with _catalog_locks.setdefault(key, asyncio.Lock()):
        now = time.monotonic()
        entry = _catalog_urls.get(key)
        if entry and entry[0] > now:
            _catalog_urls.move_to_end(key)
            return entry[1]
        _catalog_urls.pop(key, None)
        url = await upload_file(session, path, api_key, uuid4().hex + path.suffix)
        if not url:
            raise RuntimeError("Empty catalog upload URL")
        _catalog_urls[key] = (now + CATALOG_TTL, url)
        if len(_catalog_urls) > CATALOG_LIMIT:
            _catalog_urls.popitem(last=False)
        return url


# Only resolved catalog selections can enter this queue. Never enqueue user photos.
_PREFETCH_FOLDERS = {"bikes", "helmets", "jackets", "suits", "gloves", "boots"}
_prefetch_tasks: dict[Path, asyncio.Task] = {}
_prefetch_slots = WeakValueDictionary()


def prefetch_catalog(file: str) -> None:
    """Best-effort prefetch. Selection never waits for a network request."""
    path = Path(file)
    if (len(path.parts) != 4 or path.parts[0] not in _PREFETCH_FOLDERS
            or ".." in path.parts or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
            or path.stem.endswith("_silhouette")):
        return
    if path in _prefetch_tasks or len(_prefetch_tasks) >= 24:
        return
    task = asyncio.create_task(_prefetch_one(path))
    _prefetch_tasks[path] = task
    task.add_done_callback(lambda _: _prefetch_tasks.pop(path, None))


async def _prefetch_one(relative: Path) -> None:
    loop = asyncio.get_running_loop()
    serial = _prefetch_slots.setdefault(loop, asyncio.Semaphore(1))
    try:
        async with serial:
            path = BASE_DIR / relative
            if path.resolve() != BASE_DIR.resolve() / relative or not path.is_file():
                return
            from database import get_active_account

            account = await get_active_account()
            token = account.token if account else None
            if not token:
                return
            await asyncio.wait_for(upload_catalog(get_http_session(), path, token), 12)
    except Exception as exc:
        # A miss is safe: upload_catalog retries normally when generating.
        logger.warning("Catalog prefetch skipped: %s", type(exc).__name__)


async def upload_files(
    items: list[...],
    api_key: str,
) -> list[str]:
    s = get_http_session()
    tasks = []
    for index, item in enumerate(items):
        path, name = item if isinstance(item, tuple) else (item, None)
        # Only the bike and gear references are reusable. Slots 1–3 are personal.
        if isinstance(item, tuple) and name is None and (index == 0 or index >= 4):
            tasks.append(upload_catalog(s, path, api_key))
        else:
            tasks.append(upload_file(s, path, api_key, name))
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
    interval: int = 2,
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