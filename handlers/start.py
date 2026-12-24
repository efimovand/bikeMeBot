import asyncio
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, FSInputFile, InputMediaPhoto, LinkPreviewOptions

import database as db
from config import settings, is_admin
from keyboards import (
    BikeBrandCallback,
    HelmetBrandCallback,
    JacketBrandCallback,
    OnboardingContinueCallback,
    PolicyCallback,
    brands_keyboard,
    main_menu_keyboard,
    policy_keyboard, after_bike_onboarding_keyboard, GloveBrandCallback, BootBrandCallback,
)
from pathlib import Path
from states import BikeStates, HelmetStates, JacketStates, OnboardingStates, GloveStates, BootStates
from utils import config_text, _config_msg_ids


router = Router()
EXAMPLES_RESULTS_DIR = Path(settings.media_dir) / "examples" / "results"



async def send_main_menu(message_or_query, user, state: FSMContext):
    """Универсальная отправка главного меню. Всегда в единственном экземпляре."""
    await state.clear()

    text = config_text(user)
    keyboard = main_menu_keyboard(
        has_bike=user.bike_file_id is not None,
        has_helmet=user.helmet_file_id is not None,
        has_jacket=user.jacket_file_id is not None,
        has_suit=user.suit_file_id is not None,
        has_glove=user.glove_file_id is not None,
        has_boot=user.boot_file_id is not None,
        has_photos=db.photoset_is_complete(user.photoset),
        is_admin=is_admin(user.tg_id),
    )

    tg_id = user.tg_id

    if isinstance(message_or_query, Message):
        answer_target = message_or_query
    else:
        answer_target = message_or_query.message

    if isinstance(message_or_query, Message):
        sent = await message_or_query.answer(text, reply_markup=keyboard, parse_mode="HTML")
        old_msg_id = _config_msg_ids.get(tg_id)
        _config_msg_ids[tg_id] = sent.message_id
        if old_msg_id and old_msg_id != sent.message_id:
            try:
                await message_or_query.bot.delete_message(
                    message_or_query.chat.id, old_msg_id, request_timeout=3,
                )
            except Exception:
                pass
    else:
        await message_or_query.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        _config_msg_ids[tg_id] = message_or_query.message.message_id

    if user.signup_step == "notice" and await db.advance_signup(tg_id, "notice", "done"):
        try:
            await answer_target.answer(
                ("🎉 В демоверсии можно примерять экипировку без ограничений."
                 if settings.unlimited_demo else
                 f"🎉 Вы в списке приглашённых пользователей.\n"
                 f"На баланс начислено ⭐️ <b>{db.SIGNUP_TOTAL}</b> генераций.\n"
                 "Приятного использования!"),
                parse_mode="HTML",
            )
        except TelegramAPIError:
            await db.advance_signup(tg_id, "done", "notice")
            raise


_starting: dict[int, asyncio.Event] = {}


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    tg_id = message.from_user.id
    if tg_id in _starting:
        return
    _starting[tg_id] = asyncio.Event()
    try:
        await _start_once(message, state)
    finally:
        _starting.pop(tg_id).set()


async def _start_once(message: Message, state: FSMContext):
    user, _ = await db.get_or_create_user(
        tg_id=message.from_user.id,
        name=message.from_user.full_name,
    )

    if user.signup_step != "policy":
        await send_main_menu(message, user, state)
        return

    await state.set_state(OnboardingStates.waiting_policy)
    await message.answer(
        (
            "👋 Привет! Это <b>BikeMe</b> — бот, который примерит на тебя любой мотоцикл и экип.\n\n"
            "Как это работает:\n"
            "1. Выбираешь байк и цвет\n"
            "2. Выбираешь экипировку (по желанию)\n"
            "3. Загружаешь 3 своих фото\n"
            "4. ИИ генерирует фото, где ты уже на этом байке 🔥\n\n"
            "Нажимая кнопку ниже, ты соглашаешься с "
            "<a href=\"https://telegra.ph/Politika-konfidencialnosti-BikeMe-04-23\">политикой конфиденциальности</a>."
        ),
        reply_markup=policy_keyboard(),
        parse_mode="HTML",
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@router.callback_query(PolicyCallback.filter(F.action == "agree"))
async def policy_agreed(query: CallbackQuery, state: FSMContext):
    try:
        await query.answer()
    except TelegramBadRequest:
        # The callback can expire while Telegram is waiting for a slow server.
        pass
    tg_id = query.from_user.id
    while tg_id in _starting:
        await _starting[tg_id].wait()
    _starting[tg_id] = asyncio.Event()
    try:
        if not await db.advance_signup(tg_id, "policy", "notice"):
            return
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
        await _show_bikes(query, state)
    finally:
        _starting.pop(tg_id).set()


async def _show_bikes(query: CallbackQuery, state: FSMContext):
    media_group = [
        InputMediaPhoto(
            media=FSInputFile(EXAMPLES_RESULTS_DIR / f"{i}.jpg"),
            caption="✨ <b>Примеры генераций</b>" if i == 1 else None,
            parse_mode="HTML" if i == 1 else None,
        )
        for i in range(1, 10)
    ]
    try:
        await query.message.answer_media_group(media=media_group)
    except TelegramAPIError:
        # The catalog is still usable if Telegram cannot deliver the examples.
        logging.getLogger(__name__).warning("Could not deliver example photos")

    brands = await db.get_bike_brands()
    await state.update_data(onboarding=True)
    await state.set_state(BikeStates.choosing_brand)

    await query.message.answer(
        "✅ Отлично! Давай выберем твой мотоцикл.\n\n"
        "🏍 <b>Выберите бренд:</b>",
        reply_markup=brands_keyboard(brands, BikeBrandCallback, cancel_entity="bike"),
        parse_mode="HTML",
    )


async def show_onboarding_equip_screen(query: CallbackQuery, state: FSMContext) -> None:
    """Экран выбора экипировки во время онбординга."""
    user = await db.get_user_by_tg_id(query.from_user.id)
    await state.set_state(OnboardingStates.after_bike)
    await state.update_data(onboarding=True)

    lines = []
    if user.bike_file:
        lines.append(
            f"✅ Мотоцикл: <b>{user.bike_file.bike.brand} "
            f"{user.bike_file.bike.model} / {user.bike_file.color.name}</b>"
        )
    if user.helmet_file:
        lines.append(
            f"✅ Шлем: <b>{user.helmet_file.helmet.brand} "
            f"{user.helmet_file.helmet.model} / {user.helmet_file.color.name}</b>"
        )
    if user.jacket_file:
        lines.append(
            f"✅ Куртка: <b>{user.jacket_file.jacket.brand} "
            f"{user.jacket_file.jacket.model} / {user.jacket_file.color.name}</b>"
        )
    if user.glove_file:
        lines.append(
            f"✅ Перчатки: <b>{user.glove_file.glove.brand} "
            f"{user.glove_file.glove.model} / {user.glove_file.color.name}</b>"
        )
    if user.boot_file:
        lines.append(
            f"✅ Ботинки: <b>{user.boot_file.boot.brand} "
            f"{user.boot_file.boot.model} / {user.boot_file.color.name}</b>"
        )

    status = "\n".join(lines)
    text = f"{status}\n\n🏁 Хочешь добавить экипировку? Или сразу к фото 👇"

    await query.message.edit_text(
        text,
        reply_markup=after_bike_onboarding_keyboard(
            has_helmet=user.helmet_file is not None,
            has_jacket=user.jacket_file is not None,
            has_glove=user.glove_file is not None,
            has_boot=user.boot_file is not None,
        ),
        parse_mode="HTML",
    )


@router.callback_query(OnboardingContinueCallback.filter(F.action == "helmet"), OnboardingStates.after_bike)
async def onboarding_add_helmet(query: CallbackQuery, state: FSMContext):
    await query.answer()
    brands = await db.get_helmet_brands()
    await state.update_data(onboarding=True)
    await state.set_state(HelmetStates.choosing_brand)
    await query.message.edit_text(
        "🪖 <b>Выберите бренд шлема:</b>",
        reply_markup=brands_keyboard(brands, HelmetBrandCallback, cancel_entity="helmet"),
        parse_mode="HTML",
    )


@router.callback_query(OnboardingContinueCallback.filter(F.action == "jacket"), OnboardingStates.after_bike)
async def onboarding_add_jacket(query: CallbackQuery, state: FSMContext):
    await query.answer()
    brands = await db.get_jacket_brands()
    await state.update_data(onboarding=True)
    await state.set_state(JacketStates.choosing_brand)
    await query.message.edit_text(
        "🧥 <b>Выберите бренд куртки:</b>",
        reply_markup=brands_keyboard(brands, JacketBrandCallback, cancel_entity="jacket"),
        parse_mode="HTML",
    )


@router.callback_query(OnboardingContinueCallback.filter(F.action == "glove"), OnboardingStates.after_bike)
async def onboarding_add_glove(query: CallbackQuery, state: FSMContext):
    await query.answer()
    brands = await db.get_glove_brands()
    await state.update_data(onboarding=True)
    await state.set_state(GloveStates.choosing_brand)
    await query.message.edit_text(
        "🧤 <b>Выберите бренд перчаток:</b>",
        reply_markup=brands_keyboard(brands, GloveBrandCallback, cancel_entity="glove"),
        parse_mode="HTML",
    )


@router.callback_query(OnboardingContinueCallback.filter(F.action == "boot"), OnboardingStates.after_bike)
async def onboarding_add_boot(query: CallbackQuery, state: FSMContext):
    await query.answer()
    brands = await db.get_boot_brands()
    await state.update_data(onboarding=True)
    await state.set_state(BootStates.choosing_brand)
    await query.message.edit_text(
        "🥾 <b>Выберите бренд ботинок:</b>",
        reply_markup=brands_keyboard(brands, BootBrandCallback, cancel_entity="boot"),
        parse_mode="HTML",
    )


@router.callback_query(OnboardingContinueCallback.filter(F.action == "photos"), OnboardingStates.after_bike)
async def onboarding_go_photos(query: CallbackQuery, state: FSMContext):
    await query.answer()
    await state.update_data(onboarding=True)
    from handlers.photos import start_photo_upload
    await start_photo_upload(query, state)
