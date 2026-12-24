from datetime import datetime
from sqlalchemy import (
    BigInteger, Boolean, DateTime, ForeignKey, Integer,
    String, Text, UniqueConstraint, func
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Location
# ---------------------------------------------------------------------------

class Location(Base):
    __tablename__ = "location"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt: Mapped[str] = mapped_column(Text)

    bikes: Mapped[list["Bike"]] = relationship(back_populates="location")


# ---------------------------------------------------------------------------
# Bike
# ---------------------------------------------------------------------------

class Bike(Base):
    __tablename__ = "bike"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    location_id: Mapped[int] = mapped_column(ForeignKey("location.id"))
    prompt: Mapped[str] = mapped_column(Text)

    location: Mapped["Location"] = relationship(back_populates="bikes")
    colors: Mapped[list["BikeColor"]] = relationship(back_populates="bike")
    files: Mapped[list["BikeFile"]] = relationship(back_populates="bike")


class BikeColor(Base):
    __tablename__ = "bike_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    bike_id: Mapped[int | None] = mapped_column(ForeignKey("bike.id"), nullable=True)

    bike: Mapped["Bike | None"] = relationship(back_populates="colors")


class BikeFile(Base):
    __tablename__ = "bike_file"
    __table_args__ = (
        UniqueConstraint("bike_id", "color_id", name="uq_bike_file_bike_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bike_id: Mapped[int] = mapped_column(ForeignKey("bike.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("bike_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    bike: Mapped["Bike"] = relationship(back_populates="files")
    color: Mapped["BikeColor"] = relationship()


# ---------------------------------------------------------------------------
# Helmet
# ---------------------------------------------------------------------------

class Helmet(Base):
    __tablename__ = "helmet"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str] = mapped_column(Text)

    colors: Mapped[list["HelmetColor"]] = relationship(back_populates="helmet")
    files: Mapped[list["HelmetFile"]] = relationship(back_populates="helmet")


class HelmetColor(Base):
    __tablename__ = "helmet_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    helmet_id: Mapped[int | None] = mapped_column(ForeignKey("helmet.id"), nullable=True)

    helmet: Mapped["Helmet | None"] = relationship(back_populates="colors")


class HelmetFile(Base):
    __tablename__ = "helmet_file"
    __table_args__ = (
        UniqueConstraint("helmet_id", "color_id", name="uq_helmet_file_helmet_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    helmet_id: Mapped[int] = mapped_column(ForeignKey("helmet.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("helmet_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    helmet: Mapped["Helmet"] = relationship(back_populates="files")
    color: Mapped["HelmetColor"] = relationship()


# ---------------------------------------------------------------------------
# Jacket
# ---------------------------------------------------------------------------

class Jacket(Base):
    __tablename__ = "jacket"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str] = mapped_column(Text)

    colors: Mapped[list["JacketColor"]] = relationship(back_populates="jacket")
    files: Mapped[list["JacketFile"]] = relationship(back_populates="jacket")


class JacketColor(Base):
    __tablename__ = "jacket_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    jacket_id: Mapped[int | None] = mapped_column(ForeignKey("jacket.id"), nullable=True)

    jacket: Mapped["Jacket | None"] = relationship(back_populates="colors")


class JacketFile(Base):
    __tablename__ = "jacket_file"
    __table_args__ = (
        UniqueConstraint("jacket_id", "color_id", name="uq_jacket_file_jacket_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jacket_id: Mapped[int] = mapped_column(ForeignKey("jacket.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("jacket_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    jacket: Mapped["Jacket"] = relationship(back_populates="files")
    color: Mapped["JacketColor"] = relationship()


# ---------------------------------------------------------------------------
# Suit
# ---------------------------------------------------------------------------

class Suit(Base):
    __tablename__ = "suit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str] = mapped_column(Text)

    colors: Mapped[list["SuitColor"]] = relationship(back_populates="suit")
    files: Mapped[list["SuitFile"]] = relationship(back_populates="suit")


class SuitColor(Base):
    __tablename__ = "suit_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    suit_id: Mapped[int | None] = mapped_column(ForeignKey("suit.id"), nullable=True)

    suit: Mapped["Suit | None"] = relationship(back_populates="colors")


class SuitFile(Base):
    __tablename__ = "suit_file"
    __table_args__ = (
        UniqueConstraint("suit_id", "color_id", name="uq_suit_file_suit_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    suit_id: Mapped[int] = mapped_column(ForeignKey("suit.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("suit_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    suit: Mapped["Suit"] = relationship(back_populates="files")
    color: Mapped["SuitColor"] = relationship()


# ---------------------------------------------------------------------------
# Glove
# ---------------------------------------------------------------------------

class Glove(Base):
    __tablename__ = "glove"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str] = mapped_column(Text)

    colors: Mapped[list["GloveColor"]] = relationship(back_populates="glove")
    files: Mapped[list["GloveFile"]] = relationship(back_populates="glove")


class GloveColor(Base):
    __tablename__ = "glove_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    glove_id: Mapped[int | None] = mapped_column(ForeignKey("glove.id"), nullable=True)

    glove: Mapped["Glove | None"] = relationship(back_populates="colors")


class GloveFile(Base):
    __tablename__ = "glove_file"
    __table_args__ = (
        UniqueConstraint("glove_id", "color_id", name="uq_glove_file_glove_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    glove_id: Mapped[int] = mapped_column(ForeignKey("glove.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("glove_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    glove: Mapped["Glove"] = relationship(back_populates="files")
    color: Mapped["GloveColor"] = relationship()


# ---------------------------------------------------------------------------
# Boot
# ---------------------------------------------------------------------------

class Boot(Base):
    __tablename__ = "boot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    prompt: Mapped[str] = mapped_column(Text)

    colors: Mapped[list["BootColor"]] = relationship(back_populates="boot")
    files: Mapped[list["BootFile"]] = relationship(back_populates="boot")


class BootColor(Base):
    __tablename__ = "boot_color"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50))
    boot_id: Mapped[int | None] = mapped_column(ForeignKey("boot.id"), nullable=True)

    boot: Mapped["Boot | None"] = relationship(back_populates="colors")


class BootFile(Base):
    __tablename__ = "boot_file"
    __table_args__ = (
        UniqueConstraint("boot_id", "color_id", name="uq_boot_file_boot_color"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    boot_id: Mapped[int] = mapped_column(ForeignKey("boot.id"))
    color_id: Mapped[int] = mapped_column(ForeignKey("boot_color.id"))
    description: Mapped[str] = mapped_column(String(255))
    file: Mapped[str] = mapped_column(Text)

    boot: Mapped["Boot"] = relationship(back_populates="files")
    color: Mapped["BootColor"] = relationship()


# ---------------------------------------------------------------------------
# Account
# ---------------------------------------------------------------------------

class Account(Base):
    __tablename__ = "account"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    token: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="ru", server_default="ru")
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    balance: Mapped[int] = mapped_column(Integer, default=0)
    # Existing users have already completed onboarding.
    signup_step: Mapped[str] = mapped_column(String(12), server_default="done")
    spent_stars: Mapped[int] = mapped_column(Integer, default=0)

    bike_file_id: Mapped[int | None] = mapped_column(ForeignKey("bike_file.id"), nullable=True)
    helmet_file_id: Mapped[int | None] = mapped_column(ForeignKey("helmet_file.id"), nullable=True)
    jacket_file_id: Mapped[int | None] = mapped_column(ForeignKey("jacket_file.id"), nullable=True)
    suit_file_id: Mapped[int | None] = mapped_column(ForeignKey("suit_file.id"), nullable=True)
    glove_file_id: Mapped[int | None] = mapped_column(ForeignKey("glove_file.id"), nullable=True)
    boot_file_id: Mapped[int | None] = mapped_column(ForeignKey("boot_file.id"), nullable=True)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("location.id"), nullable=True)

    bike_file: Mapped["BikeFile | None"] = relationship(foreign_keys=[bike_file_id])
    helmet_file: Mapped["HelmetFile | None"] = relationship(foreign_keys=[helmet_file_id])
    jacket_file: Mapped["JacketFile | None"] = relationship(foreign_keys=[jacket_file_id])
    suit_file: Mapped["SuitFile | None"] = relationship(foreign_keys=[suit_file_id])
    glove_file: Mapped["GloveFile | None"] = relationship(foreign_keys=[glove_file_id])
    boot_file: Mapped["BootFile | None"] = relationship(foreign_keys=[boot_file_id])
    location: Mapped["Location | None"] = relationship(foreign_keys=[location_id])
    photoset: Mapped["UserPhotoset | None"] = relationship(back_populates="user", uselist=False)
    generations: Mapped[list["Generation"]] = relationship(back_populates="user")


class UserPhotoset(Base):
    __tablename__ = "user_photoset"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), unique=True)
    front_photo: Mapped[str | None] = mapped_column(Text, nullable=True)
    side_photo: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_photo: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped["User"] = relationship(back_populates="photoset")


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

class Generation(Base):
    __tablename__ = "generation"
    kie_task_id: Mapped[str | None] = mapped_column(String(160), nullable=True)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id"))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    bike_file_id: Mapped[int] = mapped_column(ForeignKey("bike_file.id"))
    helmet_file_id: Mapped[int | None] = mapped_column(ForeignKey("helmet_file.id"), nullable=True)
    jacket_file_id: Mapped[int | None] = mapped_column(ForeignKey("jacket_file.id"), nullable=True)
    suit_file_id: Mapped[int | None] = mapped_column(ForeignKey("suit_file.id"), nullable=True)
    glove_file_id: Mapped[int | None] = mapped_column(ForeignKey("glove_file.id"), nullable=True)
    boot_file_id: Mapped[int | None] = mapped_column(ForeignKey("boot_file.id"), nullable=True)

    user: Mapped["User"] = relationship(back_populates="generations")
    account: Mapped["Account"] = relationship()
    bike_file: Mapped["BikeFile"] = relationship(foreign_keys=[bike_file_id])
    helmet_file: Mapped["HelmetFile | None"] = relationship(foreign_keys=[helmet_file_id])
    jacket_file: Mapped["JacketFile | None"] = relationship(foreign_keys=[jacket_file_id])
    suit_file: Mapped["SuitFile | None"] = relationship(foreign_keys=[suit_file_id])
    glove_file: Mapped["GloveFile | None"] = relationship(foreign_keys=[glove_file_id])
    boot_file: Mapped["BootFile | None"] = relationship(foreign_keys=[boot_file_id])


# ---------------------------------------------------------------------------
# Payment
# ---------------------------------------------------------------------------

class Payment(Base):
    __tablename__ = "payment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    user_tg_id: Mapped[int] = mapped_column(BigInteger)
    # telegram_payment_charge_id — уникален, защищает от двойного начисления
    # при повторной доставке апдейта successful_payment (например, после рестарта).
    charge_id: Mapped[str] = mapped_column(String(255), unique=True)
    stars: Mapped[int] = mapped_column(Integer)
    generations: Mapped[int] = mapped_column(Integer)


# ---------------------------------------------------------------------------
# DictionaryPrompt
# ---------------------------------------------------------------------------

class DictionaryPrompt(Base):
    __tablename__ = "dictionary_prompt"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    type: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Collage
# ---------------------------------------------------------------------------

class Collage(Base):
    __tablename__ = "collage"
    __table_args__ = (
        UniqueConstraint("type", "brand", "model_id", name="uq_collage_type_brand_model"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    type: Mapped[str] = mapped_column(String(20))
    brand: Mapped[str] = mapped_column(String(50))
    model_id: Mapped[int] = mapped_column(Integer, default=0)
    models_count: Mapped[int] = mapped_column(Integer)
    file: Mapped[str] = mapped_column(Text)