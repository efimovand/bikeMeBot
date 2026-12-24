import asyncio
import logging
import random
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from config import settings
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from models import (
    Account, Generation, Location, DictionaryPrompt, Collage, Payment,
    User, UserPhotoset,
    Bike, BikeColor, BikeFile,
    Helmet, HelmetColor, HelmetFile,
    Jacket, JacketColor, JacketFile,
    Suit, SuitColor, SuitFile,
    Glove, GloveColor, GloveFile,
    Boot, BootColor, BootFile,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Engine / session
# ---------------------------------------------------------------------------

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=3,
    max_overflow=4,
    pool_pre_ping=True,     # валидировать соединение перед использованием
    pool_recycle=3600,      # рециклировать коннекты старше часа
)

SessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

_USER_OPTIONS = [
    selectinload(User.bike_file).selectinload(BikeFile.bike).selectinload(Bike.location),
    selectinload(User.bike_file).selectinload(BikeFile.color),
    selectinload(User.helmet_file).selectinload(HelmetFile.helmet),
    selectinload(User.helmet_file).selectinload(HelmetFile.color),
    selectinload(User.jacket_file).selectinload(JacketFile.jacket),
    selectinload(User.jacket_file).selectinload(JacketFile.color),
    selectinload(User.suit_file).selectinload(SuitFile.suit),
    selectinload(User.suit_file).selectinload(SuitFile.color),
    selectinload(User.glove_file).selectinload(GloveFile.glove),
    selectinload(User.glove_file).selectinload(GloveFile.color),
    selectinload(User.boot_file).selectinload(BootFile.boot),
    selectinload(User.boot_file).selectinload(BootFile.color),
    selectinload(User.location),
    selectinload(User.photoset),
]


async def get_user_by_tg_id(tg_id: int) -> User | None:
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.tg_id == tg_id).options(*_USER_OPTIONS)
        )
        return result.scalar_one_or_none()


async def get_user_minimal(tg_id: int) -> User | None:
    """Чтение юзера без relations — для случаев, когда нужны только скаляры (balance, *_id)."""
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.tg_id == tg_id)
        )
        return result.scalar_one_or_none()


STARTING_BALANCE = 3
SIGNUP_BONUS = 7
SIGNUP_TOTAL = STARTING_BALANCE + SIGNUP_BONUS


async def get_or_create_user(
    tg_id: int, name: str | None = None
) -> tuple[User, bool]:
    # Telegram may deliver a second /start before the first transaction commits.
    async with get_session() as session:
        created = await session.scalar(
            insert(User)
            .values(tg_id=tg_id, name=name, balance=SIGNUP_TOTAL, signup_step="policy")
            .on_conflict_do_nothing(index_elements=[User.tg_id])
            .returning(User)
        )
        if created is not None:
            return created, True
        result = await session.execute(
            select(User).where(User.tg_id == tg_id).options(*_USER_OPTIONS)
        )
        return result.scalar_one(), False


async def advance_signup(tg_id: int, expected: str, next_step: str) -> bool:
    """Only one callback may advance a given step, even after a bot restart."""
    async with get_session() as session:
        changed_id = await session.scalar(
            update(User)
            .where(User.tg_id == tg_id, User.signup_step == expected)
            .values(signup_step=next_step)
            .returning(User.id)
        )
        return changed_id is not None


async def update_user_bike_file(tg_id: int, bike_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(bike_file_id=bike_file_id)
        )


async def update_user_helmet_file(tg_id: int, helmet_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(helmet_file_id=helmet_file_id)
        )


async def apply_payment(tg_id: int, charge_id: str, stars: int, generations: int) -> int | None:
    """Идемпотентно проводит успешный платёж в одной транзакции:
    записывает Payment (unique по charge_id), пополняет balance и spent_stars.
    Возвращает новый баланс или None, если этот charge_id уже был обработан."""
    try:
        async with get_session() as session:
            session.add(Payment(
                user_tg_id=tg_id,
                charge_id=charge_id,
                stars=stars,
                generations=generations,
            ))
            await session.flush()  # IntegrityError здесь, если платёж уже проведён
            result = await session.execute(
                update(User)
                .where(User.tg_id == tg_id)
                .values(
                    balance=User.balance + generations,
                    spent_stars=User.spent_stars + stars,
                )
                .returning(User.balance)
            )
            return result.scalar_one()
    except IntegrityError:
        logger.info("Payment %s already processed — skipping", charge_id)
        return None


async def add_balance(tg_id: int, amount: int) -> int:
    """Пополняет баланс на указанное количество генераций. Возвращает новый баланс."""
    async with get_session() as session:
        await session.execute(
            update(User)
            .where(User.tg_id == tg_id)
            .values(balance=User.balance + amount)
        )
        result = await session.execute(
            select(User.balance).where(User.tg_id == tg_id)
        )
        return result.scalar_one()


async def decrement_balance(tg_id: int) -> int:
    """Атомарно уменьшает баланс на 1, не допуская отрицательных значений.
    Возвращает текущий баланс пользователя после операции."""
    async with get_session() as session:
        result = await session.execute(
            update(User)
            .where(User.tg_id == tg_id, User.balance > 0)
            .values(balance=User.balance - 1)
            .returning(User.balance)
        )
        new_balance = result.scalar_one_or_none()
        if new_balance is not None:
            return new_balance
        # Баланс был уже 0 — возвращаем текущее значение
        result = await session.execute(
            select(User.balance).where(User.tg_id == tg_id)
        )
        return result.scalar_one()


# ---------------------------------------------------------------------------
# UserPhotoset
# ---------------------------------------------------------------------------

async def upsert_user_photoset(
    user_id: int,
    front_photo: str | None = None,
    side_photo: str | None = None,
    body_photo: str | None = None,
) -> UserPhotoset:
    async with get_session() as session:
        result = await session.execute(
            select(UserPhotoset).where(UserPhotoset.user_id == user_id)
        )
        photoset = result.scalar_one_or_none()

        if photoset is None:
            photoset = UserPhotoset(
                user_id=user_id,
                front_photo=front_photo,
                side_photo=side_photo,
                body_photo=body_photo,
            )
            session.add(photoset)
        else:
            if front_photo is not None:
                photoset.front_photo = front_photo
            if side_photo is not None:
                photoset.side_photo = side_photo
            if body_photo is not None:
                photoset.body_photo = body_photo

        await session.flush()
        return photoset


def photoset_is_complete(photoset: UserPhotoset | None) -> bool:
    return (
        photoset is not None
        and photoset.front_photo is not None
        and photoset.side_photo is not None
        and photoset.body_photo is not None
    )


# ---------------------------------------------------------------------------
# Location
# ---------------------------------------------------------------------------

async def get_all_locations() -> list[Location]:
    async with get_session() as session:
        result = await session.execute(select(Location).order_by(Location.name))
        return list(result.scalars().all())


async def get_location_by_id(location_id: int) -> Location | None:
    async with get_session() as session:
        result = await session.execute(
            select(Location).where(Location.id == location_id)
        )
        return result.scalar_one_or_none()


async def update_user_location(tg_id: int, location_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(location_id=location_id)
        )


async def clear_user_location(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(location_id=None)
        )


# ---------------------------------------------------------------------------
# Bike
# ---------------------------------------------------------------------------

async def get_bike_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Bike.brand).distinct().order_by(Bike.brand)
        )
        return list(result.scalars().all())


async def get_bike_models(brand: str) -> list[Bike]:
    async with get_session() as session:
        result = await session.execute(
            select(Bike).where(Bike.brand == brand).order_by(Bike.model)
        )
        return list(result.scalars().all())


async def get_bike_colors(bike_id: int) -> list[BikeColor]:
    async with get_session() as session:
        result = await session.execute(
            select(BikeColor)
            .where((BikeColor.bike_id == bike_id) | (BikeColor.bike_id.is_(None)))
            .order_by(BikeColor.id)
        )
        return list(result.scalars().all())


async def get_bike_file(bike_id: int, color_id: int) -> BikeFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(BikeFile)
            .where(BikeFile.bike_id == bike_id, BikeFile.color_id == color_id)
            .options(
                selectinload(BikeFile.bike).selectinload(Bike.location),
                selectinload(BikeFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_bike_file_by_id(bike_file_id: int) -> BikeFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(BikeFile)
            .where(BikeFile.id == bike_file_id)
            .options(
                selectinload(BikeFile.bike).selectinload(Bike.location),
                selectinload(BikeFile.color),
            )
        )
        return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Helmet
# ---------------------------------------------------------------------------

async def get_helmet_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Helmet.brand).distinct().order_by(Helmet.brand)
        )
        return list(result.scalars().all())


async def get_helmet_models(brand: str) -> list[Helmet]:
    async with get_session() as session:
        result = await session.execute(
            select(Helmet).where(Helmet.brand == brand).order_by(Helmet.model)
        )
        return list(result.scalars().all())


async def get_helmet_colors(helmet_id: int) -> list[HelmetColor]:
    async with get_session() as session:
        result = await session.execute(
            select(HelmetColor)
            .where(
                (HelmetColor.helmet_id == helmet_id) | (HelmetColor.helmet_id.is_(None))
            )
            .order_by(HelmetColor.id)
        )
        return list(result.scalars().all())


async def get_helmet_file(helmet_id: int, color_id: int) -> HelmetFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(HelmetFile)
            .where(HelmetFile.helmet_id == helmet_id, HelmetFile.color_id == color_id)
            .options(
                selectinload(HelmetFile.helmet),
                selectinload(HelmetFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_helmet_file_by_id(helmet_file_id: int) -> HelmetFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(HelmetFile)
            .where(HelmetFile.id == helmet_file_id)
            .options(
                selectinload(HelmetFile.helmet),
                selectinload(HelmetFile.color),
            )
        )
        return result.scalar_one_or_none()


async def clear_user_helmet_file(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(helmet_file_id=None)
        )


# ---------------------------------------------------------------------------
# Jacket
# ---------------------------------------------------------------------------

async def get_jacket_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Jacket.brand).distinct().order_by(Jacket.brand)
        )
        return list(result.scalars().all())


async def get_jacket_models(brand: str) -> list[Jacket]:
    async with get_session() as session:
        result = await session.execute(
            select(Jacket).where(Jacket.brand == brand).order_by(Jacket.model)
        )
        return list(result.scalars().all())


async def get_jacket_colors(jacket_id: int) -> list[JacketColor]:
    async with get_session() as session:
        result = await session.execute(
            select(JacketColor)
            .where(
                (JacketColor.jacket_id == jacket_id) | (JacketColor.jacket_id.is_(None))
            )
            .order_by(JacketColor.id)
        )
        return list(result.scalars().all())


async def get_jacket_file(jacket_id: int, color_id: int) -> JacketFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(JacketFile)
            .where(JacketFile.jacket_id == jacket_id, JacketFile.color_id == color_id)
            .options(
                selectinload(JacketFile.jacket),
                selectinload(JacketFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_jacket_file_by_id(jacket_file_id: int) -> JacketFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(JacketFile)
            .where(JacketFile.id == jacket_file_id)
            .options(
                selectinload(JacketFile.jacket),
                selectinload(JacketFile.color),
            )
        )
        return result.scalar_one_or_none()


async def update_user_jacket_file(tg_id: int, jacket_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(jacket_file_id=jacket_file_id, suit_file_id=None)
        )


async def clear_user_jacket_file(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(jacket_file_id=None)
        )


# ---------------------------------------------------------------------------
# Suit
# ---------------------------------------------------------------------------

async def get_suit_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Suit.brand).distinct().order_by(Suit.brand)
        )
        return list(result.scalars().all())


async def get_suit_models(brand: str) -> list[Suit]:
    async with get_session() as session:
        result = await session.execute(
            select(Suit).where(Suit.brand == brand).order_by(Suit.model)
        )
        return list(result.scalars().all())


async def get_suit_colors(suit_id: int) -> list[SuitColor]:
    async with get_session() as session:
        result = await session.execute(
            select(SuitColor)
            .where(
                (SuitColor.suit_id == suit_id) | (SuitColor.suit_id.is_(None))
            )
            .order_by(SuitColor.id)
        )
        return list(result.scalars().all())


async def get_suit_file(suit_id: int, color_id: int) -> SuitFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(SuitFile)
            .where(SuitFile.suit_id == suit_id, SuitFile.color_id == color_id)
            .options(
                selectinload(SuitFile.suit),
                selectinload(SuitFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_suit_file_by_id(suit_file_id: int) -> SuitFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(SuitFile)
            .where(SuitFile.id == suit_file_id)
            .options(
                selectinload(SuitFile.suit),
                selectinload(SuitFile.color),
            )
        )
        return result.scalar_one_or_none()


async def update_user_suit_file(tg_id: int, suit_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(suit_file_id=suit_file_id, jacket_file_id=None)
        )


async def clear_user_suit_file(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(suit_file_id=None)
        )


# ---------------------------------------------------------------------------
# Glove
# ---------------------------------------------------------------------------

async def get_glove_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Glove.brand).distinct().order_by(Glove.brand)
        )
        return list(result.scalars().all())


async def get_glove_models(brand: str) -> list[Glove]:
    async with get_session() as session:
        result = await session.execute(
            select(Glove).where(Glove.brand == brand).order_by(Glove.model)
        )
        return list(result.scalars().all())


async def get_glove_colors(glove_id: int) -> list[GloveColor]:
    async with get_session() as session:
        result = await session.execute(
            select(GloveColor)
            .where(
                (GloveColor.glove_id == glove_id) | (GloveColor.glove_id.is_(None))
            )
            .order_by(GloveColor.id)
        )
        return list(result.scalars().all())


async def get_glove_file(glove_id: int, color_id: int) -> GloveFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(GloveFile)
            .where(GloveFile.glove_id == glove_id, GloveFile.color_id == color_id)
            .options(
                selectinload(GloveFile.glove),
                selectinload(GloveFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_glove_file_by_id(glove_file_id: int) -> GloveFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(GloveFile)
            .where(GloveFile.id == glove_file_id)
            .options(
                selectinload(GloveFile.glove),
                selectinload(GloveFile.color),
            )
        )
        return result.scalar_one_or_none()


async def update_user_glove_file(tg_id: int, glove_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(glove_file_id=glove_file_id)
        )


async def clear_user_glove_file(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(glove_file_id=None)
        )


# ---------------------------------------------------------------------------
# Boot
# ---------------------------------------------------------------------------

async def get_boot_brands() -> list[str]:
    async with get_session() as session:
        result = await session.execute(
            select(Boot.brand).distinct().order_by(Boot.brand)
        )
        return list(result.scalars().all())


async def get_boot_models(brand: str) -> list[Boot]:
    async with get_session() as session:
        result = await session.execute(
            select(Boot).where(Boot.brand == brand).order_by(Boot.model)
        )
        return list(result.scalars().all())


async def get_boot_colors(boot_id: int) -> list[BootColor]:
    async with get_session() as session:
        result = await session.execute(
            select(BootColor)
            .where(
                (BootColor.boot_id == boot_id) | (BootColor.boot_id.is_(None))
            )
            .order_by(BootColor.id)
        )
        return list(result.scalars().all())


async def get_boot_file(boot_id: int, color_id: int) -> BootFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(BootFile)
            .where(BootFile.boot_id == boot_id, BootFile.color_id == color_id)
            .options(
                selectinload(BootFile.boot),
                selectinload(BootFile.color),
            )
        )
        return result.scalar_one_or_none()


async def get_boot_file_by_id(boot_file_id: int) -> BootFile | None:
    async with get_session() as session:
        result = await session.execute(
            select(BootFile)
            .where(BootFile.id == boot_file_id)
            .options(
                selectinload(BootFile.boot),
                selectinload(BootFile.color),
            )
        )
        return result.scalar_one_or_none()


async def update_user_boot_file(tg_id: int, boot_file_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(boot_file_id=boot_file_id)
        )


async def clear_user_boot_file(tg_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(User).where(User.tg_id == tg_id).values(boot_file_id=None)
        )


# ---------------------------------------------------------------------------
# Account (ротация токенов)
# ---------------------------------------------------------------------------

async def get_active_account() -> Account | None:
    async with get_session() as session:
        result = await session.execute(
            select(Account)
            .where(Account.is_active == True)  # noqa: E712
            .order_by(func.random())
            .limit(1)
        )
        return result.scalar_one_or_none()


async def deactivate_account(account_id: int) -> None:
    async with get_session() as session:
        await session.execute(
            update(Account).where(Account.id == account_id).values(is_active=False)
        )


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

async def create_generation(
    user_id: int,
    account_id: int,
    bike_file: BikeFile,
    helmet_file_id: int | None = None,
    jacket_file_id: int | None = None,
    suit_file_id: int | None = None,
    glove_file_id: int | None = None,
    boot_file_id: int | None = None,
) -> Generation:
    async with get_session() as session:
        generation = Generation(
            user_id=user_id,
            account_id=account_id,
            bike_file_id=bike_file.id,
            helmet_file_id=helmet_file_id,
            jacket_file_id=jacket_file_id,
            suit_file_id=suit_file_id,
            glove_file_id=glove_file_id,
            boot_file_id=boot_file_id,
            status="pending",
        )
        session.add(generation)
        await session.flush()
        return generation


async def update_generation_status(generation_id: int, status: str) -> None:
    async with get_session() as session:
        await session.execute(
            update(Generation)
            .where(Generation.id == generation_id)
            .values(status=status, updated_date=func.now())
        )


async def remember_task(generation_id, task_id):
    async with get_session() as session:
        await session.execute(update(Generation).where(
            Generation.id == generation_id
        ).values(kie_task_id=task_id))


async def pending_tasks():
    async with get_session() as session:
        await session.execute(update(Generation).where(
            Generation.status == "pending", Generation.kie_task_id.is_(None)
        ).values(status="failed", updated_date=func.now()))
        rows = await session.execute(
            select(Generation.id, User.tg_id, Generation.kie_task_id, Account.token)
            .select_from(Generation).join(User, User.id == Generation.user_id)
            .join(Account, Account.id == Generation.account_id)
            .where(Generation.status == "pending")
        )
        return rows.all()


async def count_generations_for_user(user_id: int) -> int:
    """Сколько генераций уже было у пользователя (для детекта 'новый')."""
    async with get_session() as session:
        return await session.scalar(
            select(func.count(Generation.id)).where(Generation.user_id == user_id)
        ) or 0


async def get_admin_stats() -> dict:
    """Сводка для админ-панели: пользователи, генерации, аккаунты KIE."""
    month_start = func.date_trunc("month", func.now())
    async with get_session() as session:
        total_users = await session.scalar(select(func.count(User.id))) or 0
        new_users_month = await session.scalar(
            select(func.count(User.id)).where(User.created_date >= month_start)
        ) or 0
        gens_total = await session.scalar(select(func.count(Generation.id))) or 0
        gens_month = await session.scalar(
            select(func.count(Generation.id)).where(Generation.created_date >= month_start)
        ) or 0
        gens_success_month = await session.scalar(
            select(func.count(Generation.id)).where(
                Generation.created_date >= month_start,
                Generation.status == "success",
            )
        ) or 0
        accounts = list((await session.execute(select(Account).order_by(Account.id))).scalars().all())

    return {
        "total_users": total_users,
        "new_users_month": new_users_month,
        "gens_total": gens_total,
        "gens_month": gens_month,
        "gens_success_month": gens_success_month,
        "gens_failed_month": gens_month - gens_success_month,
        "accounts": accounts,
    }


async def get_catalog_counts() -> dict[str, int]:
    async with get_session() as session:
        result = await session.execute(
            select(
                select(func.count(Bike.id)).scalar_subquery().label("bikes"),
                select(func.count(Helmet.id)).scalar_subquery().label("helmets"),
                select(func.count(Jacket.id)).scalar_subquery().label("jackets"),
                select(func.count(Suit.id)).scalar_subquery().label("suits"),
                select(func.count(Glove.id)).scalar_subquery().label("gloves"),
                select(func.count(Boot.id)).scalar_subquery().label("boots"),
            )
        )
        return dict(result.one()._mapping)


# ---------------------------------------------------------------------------
# DictionaryPrompt (TTL-кеш, чтобы правки админа подхватывались за TTL секунд)
# ---------------------------------------------------------------------------

_DICT_PROMPTS_TTL = 60.0  # секунд
_dict_prompts_cache: dict[str, tuple[list[DictionaryPrompt], float]] = {}


async def get_prompts_by_type(type: str) -> list[DictionaryPrompt]:
    now = time.monotonic()
    cached = _dict_prompts_cache.get(type)
    if cached and now - cached[1] < _DICT_PROMPTS_TTL:
        return cached[0]

    async with get_session() as session:
        result = await session.execute(
            select(DictionaryPrompt).where(DictionaryPrompt.type == type)
        )
        prompts = list(result.scalars().all())
    _dict_prompts_cache[type] = (prompts, now)
    return prompts


async def get_default_prompt() -> DictionaryPrompt | None:
    prompts = await get_prompts_by_type("default")
    return prompts[0] if prompts else None


# ---------------------------------------------------------------------------
# Silhouettes
# ---------------------------------------------------------------------------

def _find_silhouette(model_dir, model_slug: str):
    candidate = model_dir / f"{model_slug}_silhouette.jpg"
    return candidate if candidate.exists() else None


async def _get_bike_items_for_collage(brand: str):
    """Собирает (model_name, silhouette_path_or_none) для коллажа бренда байков.
    Силуэты должны быть пре-сгенерированы через `python make_silhouettes.py`.
    Если силуэт отсутствует — байк попадёт в коллаж без картинки + warning в лог."""
    from pathlib import Path
    from config import settings

    async with get_session() as session:
        result = await session.execute(
            select(Bike)
            .where(Bike.brand == brand)
            .options(selectinload(Bike.files))
            .order_by(Bike.model)
        )
        bikes = list(result.scalars().all())

    base_dir = Path(settings.media_dir)
    items = []

    for bike in bikes:
        if not bike.files:
            items.append((bike.model, None))
            continue

        file_path = base_dir / bike.files[0].file
        model_dir = file_path.parent
        model_slug = model_dir.name

        silhouette = _find_silhouette(model_dir, model_slug)
        if silhouette is None:
            dst = model_dir / f"{model_slug}_silhouette.jpg"
            logger.info(
                "Silhouette missing for %s %s — auto-generating...", brand, bike.model,
            )
            try:
                from make_silhouettes import make_silhouette
                await asyncio.get_event_loop().run_in_executor(
                    None, make_silhouette, file_path, dst,
                )
                silhouette = dst
            except Exception as exc:
                logger.warning(
                    "Failed to auto-generate silhouette for %s %s: %s", brand, bike.model, exc,
                )
                items.append((bike.model, None))
                continue

        items.append((bike.model, str(silhouette.relative_to(base_dir))))

    return items

# ---------------------------------------------------------------------------
# Collage
# ---------------------------------------------------------------------------

# NOTE: кеш коллажей инвалидируется только по изменению COUNT(*) моделей в бренде.
# Если ровно один айтем удалён и ровно один добавлен (count тот же), кеш останется
# протухшим. После таких ручных правок в БД админу нужно прогнать
# `python collage.py --force` для пересборки. Полноценный фикс потребует миграции
# (добавить max_id/signature в таблицу collage).
async def get_brand_collage_state(type: str, brand: str):
    model_map = {
        "bike": Bike,
        "helmet": Helmet,
        "jacket": Jacket,
        "suit": Suit,
        "glove": Glove,
        "boot":   Boot,
    }
    Model = model_map[type]

    async with get_session() as session:
        result = await session.execute(
            select(
                func.count(Model.id).label("current_count"),
                Collage.file,
                Collage.models_count,
            )
            .where(Model.brand == brand)
            .outerjoin(
                Collage,
                (Collage.type == type) & (Collage.brand == brand) & (Collage.model_id == 0)
            )
            .group_by(Collage.file, Collage.models_count)
        )
        return result.one()


async def get_color_collage_state(type: str, brand: str, model_id: int):
    file_map = {
        "helmet": (HelmetFile, HelmetFile.helmet_id),
        "jacket": (JacketFile, JacketFile.jacket_id),
        "suit":   (SuitFile,   SuitFile.suit_id),
        "glove":  (GloveFile,  GloveFile.glove_id),
        "boot":   (BootFile,   BootFile.boot_id),
    }
    FileModel, fk_col = file_map[type]

    async with get_session() as session:
        result = await session.execute(
            select(
                func.count(FileModel.id).label("current_count"),
                Collage.file,
                Collage.models_count,
            )
            .where(fk_col == model_id)
            .outerjoin(
                Collage,
                (Collage.type == type) & (Collage.brand == brand) & (Collage.model_id == model_id)
            )
            .group_by(Collage.file, Collage.models_count)
        )
        return result.one()


async def upsert_brand_collage(type: str, brand: str, file_path: str, count: int) -> None:
    async with get_session() as session:
        result = await session.execute(
            select(Collage).where(Collage.type == type, Collage.brand == brand, Collage.model_id == 0)
        )
        cached = result.scalar_one_or_none()
        if cached:
            cached.file = file_path
            cached.models_count = count
        else:
            session.add(Collage(type=type, brand=brand, model_id=0, file=file_path, models_count=count))


async def upsert_color_collage(type: str, brand: str, model_id: int, file_path: str, count: int) -> None:
    async with get_session() as session:
        result = await session.execute(
            select(Collage).where(
                Collage.type == type, Collage.brand == brand, Collage.model_id == model_id
            )
        )
        cached = result.scalar_one_or_none()
        if cached:
            cached.file = file_path
            cached.models_count = count
        else:
            session.add(Collage(
                type=type, brand=brand, model_id=model_id, file=file_path, models_count=count
            ))


async def get_items_for_collage(item_type: str, brand: str) -> list[tuple[str, str | None]]:
    if item_type == "bike":
        return await _get_bike_items_for_collage(brand)

    model_map = {
        "helmet": (Helmet, HelmetFile, Helmet.model),
        "jacket": (Jacket, JacketFile, Jacket.model),
        "suit": (Suit, SuitFile, Suit.model),
        "glove": (Glove, GloveFile, Glove.model),
        "boot": (Boot, BootFile, Boot.model),
    }
    Model, FileModel, order_col = model_map[item_type]

    async with get_session() as session:
        result = await session.execute(
            select(Model).where(Model.brand == brand)
            .options(selectinload(Model.files))
            .order_by(order_col)
        )
        rows = result.scalars().all()

        def pick_file(files):
            if not files:
                return None
            if item_type == "helmet":
                for f in files:
                    if f.color_id == 1:
                        return f.file
                return files[0].file
            return random.choice(files).file

        return [(r.model, pick_file(r.files)) for r in rows]


async def get_colors_for_collage(item_type: str, model_id: int) -> list[tuple[str, str | None]]:
    file_map = {
        "helmet": (HelmetFile, HelmetFile.helmet_id),
        "jacket": (JacketFile, JacketFile.jacket_id),
        "suit":   (SuitFile,   SuitFile.suit_id),
        "glove":  (GloveFile,  GloveFile.glove_id),
        "boot":   (BootFile,   BootFile.boot_id),
    }
    FileModel, fk_col = file_map[item_type]

    async with get_session() as session:
        result = await session.execute(
            select(FileModel)
            .where(fk_col == model_id)
            .options(selectinload(FileModel.color))
            .order_by(FileModel.id)
        )
        files = result.scalars().all()
        return [(f.color.name, f.file) for f in files]