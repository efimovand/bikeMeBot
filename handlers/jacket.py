from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile
import database as db
from kie_ai import prefetch_catalog
from config import is_admin
from collage import get_or_build_brand_collage, get_or_build_color_collage
from keyboards import (
    BackCallback,
    JacketBrandCallback, JacketColorCallback, JacketModelCallback,
    MenuCallback, brands_keyboard, jacket_colors_keyboard,
    jacket_models_keyboard, main_menu_keyboard,
)
from states import JacketStates, OnboardingStates
from utils import config_text, safe_delete, safe_delete_by_id
from database import photoset_is_complete


router = Router()


@router.callback_query(MenuCallback.filter(F.action == "jacket"))
async def on_jacket_menu(query: CallbackQuery, state: FSMContext):
    await query.answer()
    brands = await db.get_jacket_brands()
    user = await db.get_user_by_tg_id(query.from_user.id)

    warning = ""
    if user.suit_file_id is not None:
        warning = "❗ <i>Куртка заменит выбранный комбинезон.</i>\n\n"

    await state.set_state(JacketStates.choosing_brand)
    await query.message.edit_text(
        f"{warning}🧥 <b>Выберите бренд куртки:</b>",
        reply_markup=brands_keyboard(brands, JacketBrandCallback, cancel_entity="jacket"),
        parse_mode="HTML",
    )


@router.callback_query(JacketBrandCallback.filter(), JacketStates.choosing_brand)
async def on_jacket_brand(query: CallbackQuery, callback_data: JacketBrandCallback, state: FSMContext):
    await query.answer()
    brand = callback_data.brand

    collage_path = await get_or_build_brand_collage("jacket", brand)
    jackets = await db.get_jacket_models(brand)

    await state.update_data(brand=brand)
    await state.set_state(JacketStates.choosing_model)
    await safe_delete(query.message)

    photo_msg = await query.message.answer_photo(photo=FSInputFile(collage_path))
    text_msg = await query.message.answer(
        f"🧥 <b>{brand}</b> — выберите модель:",
        reply_markup=jacket_models_keyboard(jackets),
        parse_mode="HTML",
    )
    await state.update_data(collage_msg_id=photo_msg.message_id, menu_msg_id=text_msg.message_id)


@router.callback_query(BackCallback.filter((F.entity == "jacket") & (F.step == "to_brand")), JacketStates.choosing_model)
async def on_jacket_back_to_brand(query: CallbackQuery, state: FSMContext):
    await query.answer()
    data = await state.get_data()

    collage_msg_id = data.get("collage_msg_id")
    if collage_msg_id:
        try:
            await query.bot.delete_message(query.message.chat.id, collage_msg_id)
        except Exception:
            pass

    brands = await db.get_jacket_brands()
    user = await db.get_user_by_tg_id(query.from_user.id)
    warning = "❗ <i>Куртка заменит выбранный комбинезон.</i>\n\n" if user.suit_file_id is not None else ""

    await state.set_state(JacketStates.choosing_brand)
    await query.message.edit_text(
        f"{warning}🧥 <b>Выберите бренд куртки:</b>",
        reply_markup=brands_keyboard(brands, JacketBrandCallback, cancel_entity="jacket"),
        parse_mode="HTML",
    )


@router.callback_query(JacketModelCallback.filter(), JacketStates.choosing_model)
async def on_jacket_model(query: CallbackQuery, callback_data: JacketModelCallback, state: FSMContext):
    await query.answer()

    data = await state.get_data()
    brand = data.get("brand", "")

    jackets = await db.get_jacket_models(brand)
    jacket = next((j for j in jackets if j.id == callback_data.jacket_id), None)
    model_name = jacket.model if jacket else ""

    colors = await db.get_jacket_colors(callback_data.jacket_id)

    await state.update_data(jacket_id=callback_data.jacket_id)
    await state.set_state(JacketStates.choosing_color)

    collage_msg_id = data.get("collage_msg_id")
    if collage_msg_id:
        await safe_delete_by_id(query.bot, query.message.chat.id, collage_msg_id)

    color_collage_path = await get_or_build_color_collage(
        "jacket", brand, callback_data.jacket_id, model_name
    )
    await safe_delete(query.message)

    photo_msg = await query.message.answer_photo(photo=FSInputFile(color_collage_path))
    text_msg = await query.message.answer(
        "🎨 Выберите расцветку:",
        reply_markup=jacket_colors_keyboard(colors, callback_data.jacket_id),
        parse_mode="HTML",
    )
    await state.update_data(collage_msg_id=photo_msg.message_id, menu_msg_id=text_msg.message_id)


@router.callback_query(BackCallback.filter((F.entity == "jacket") & (F.step == "to_model")), JacketStates.choosing_color)
async def on_jacket_back_to_model(query: CallbackQuery, state: FSMContext):
    await query.answer()
    data = await state.get_data()
    brand = data.get("brand", "")

    collage_msg_id = data.get("collage_msg_id")
    if collage_msg_id:
        try:
            await query.bot.delete_message(query.message.chat.id, collage_msg_id)
        except Exception:
            pass

    jackets = await db.get_jacket_models(brand)
    collage_path = await get_or_build_brand_collage("jacket", brand)

    await state.set_state(JacketStates.choosing_model)
    await safe_delete(query.message)

    photo_msg = await query.message.answer_photo(photo=FSInputFile(collage_path))
    text_msg = await query.message.answer(
        f"🧥 <b>{brand}</b> — выберите модель:",
        reply_markup=jacket_models_keyboard(jackets),
        parse_mode="HTML",
    )
    await state.update_data(collage_msg_id=photo_msg.message_id, menu_msg_id=text_msg.message_id)


@router.callback_query(JacketColorCallback.filter(), JacketStates.choosing_color)
async def on_jacket_color(query: CallbackQuery, callback_data: JacketColorCallback, state: FSMContext):
    jacket_file = await db.get_jacket_file(callback_data.jacket_id, callback_data.color_id)
    if not jacket_file:
        await query.answer("❌ Фото для этой комбинации не найдено.", show_alert=True)
        return

    await query.answer()
    await db.update_user_jacket_file(query.from_user.id, jacket_file.id)
    prefetch_catalog(jacket_file.file)

    data = await state.get_data()
    collage_msg_id = data.get("collage_msg_id")
    if collage_msg_id:
        await safe_delete_by_id(query.bot, query.message.chat.id, collage_msg_id)

    user = await db.get_user_by_tg_id(query.from_user.id)
    onboarding = data.get("onboarding", False)

    if onboarding:
        from handlers.start import show_onboarding_equip_screen
        await show_onboarding_equip_screen(query, state)
    else:
        await state.clear()
        await query.message.edit_text(
            config_text(user),
            reply_markup=main_menu_keyboard(
                has_bike=user.bike_file_id is not None,
                has_helmet=user.helmet_file_id is not None,
                has_jacket=True,
                has_suit=user.suit_file_id is not None,
                has_glove=user.glove_file_id is not None,
                has_boot=user.boot_file_id is not None,
                has_photos=photoset_is_complete(user.photoset),
                is_admin=is_admin(user.tg_id),
            ),
            parse_mode="HTML",
        )


@router.callback_query(BackCallback.filter((F.entity == "jacket") & (F.step == "to_menu")), JacketStates.choosing_brand)
async def on_jacket_cancel(query: CallbackQuery, state: FSMContext):
    await query.answer()
    data = await state.get_data()
    onboarding = data.get("onboarding", False)
    if onboarding:
        await state.set_state(OnboardingStates.after_bike)
        await state.update_data(onboarding=True)
        from handlers.start import show_onboarding_equip_screen
        await show_onboarding_equip_screen(query, state)
    else:
        from handlers.start import send_main_menu
        user = await db.get_user_by_tg_id(query.from_user.id)
        await safe_delete(query.message)
        await send_main_menu(query.message, user, state)

@router.callback_query(MenuCallback.filter(F.action == "jacket_remove"))
async def on_jacket_remove(query: CallbackQuery, state: FSMContext):
    await query.answer()
    await db.clear_user_jacket_file(query.from_user.id)
    user = await db.get_user_by_tg_id(query.from_user.id)
    await query.message.edit_text(
        config_text(user),
        reply_markup=main_menu_keyboard(
            has_bike=user.bike_file_id is not None,
            has_helmet=user.helmet_file_id is not None,
            has_jacket=False,
            has_suit=user.suit_file_id is not None,
            has_glove=user.glove_file_id is not None,
            has_boot=user.boot_file_id is not None,
            has_photos=photoset_is_complete(user.photoset),
            is_admin=is_admin(user.tg_id),
        ),
        parse_mode="HTML",
    )