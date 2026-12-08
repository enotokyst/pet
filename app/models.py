import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base
from .security import check_password_hash, generate_password_hash


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="USER")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)
    premium_expiry: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    presentations: Mapped[list["Presentation"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan", lazy="raise"
    )
    images: Mapped[list["GeneratedImage"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan", lazy="raise"
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def can_use_ai(self) -> bool:
        return self.role in {"PREMIUM", "ADMIN", "SUPERADMIN"}

    def is_admin(self) -> bool:
        return self.role in {"ADMIN", "SUPERADMIN"}

    def is_superadmin(self) -> bool:
        return self.role == "SUPERADMIN"


class Presentation(Base):
    __tablename__ = "presentations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    style: Mapped[str] = mapped_column(String(50), nullable=False, default="minimal")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False)
    pptx_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_docx_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_docx_images_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    owner: Mapped[User] = relationship(back_populates="presentations", lazy="raise")
    slides: Mapped[list["Slide"]] = relationship(
        back_populates="presentation",
        cascade="all, delete-orphan",
        order_by="Slide.position",
        lazy="raise",
    )

    def get_docx_images(self) -> list[str]:
        try:
            images = json.loads(self.source_docx_images_json or "[]")
        except Exception:
            images = []
        return [image for image in images if image]

    def set_docx_images(self, images: list[str]) -> None:
        self.source_docx_images_json = json.dumps(images or [], ensure_ascii=False)


class Layout(Base):
    __tablename__ = "layouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    structure_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Slide(Base):
    __tablename__ = "slides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    presentation_id: Mapped[int] = mapped_column(ForeignKey("presentations.id"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    text_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    layout_name: Mapped[str] = mapped_column(String(100), nullable=False, default="title_content")
    image_source_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="NONE")

    presentation: Mapped[Presentation] = relationship(back_populates="slides", lazy="raise")


class LayoutUse(Base):
    __tablename__ = "layout_uses"

    layout_id: Mapped[int] = mapped_column(ForeignKey("layouts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)


class GeneratedImage(Base):
    __tablename__ = "images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="READY")
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    used_in_slide_id: Mapped[Optional[int]] = mapped_column(ForeignKey("slides.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)

    owner: Mapped[User] = relationship(back_populates="images", lazy="raise")


class AdminLog(Base):
    __tablename__ = "admin_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, nullable=False)


class SlideDesign(Base):
    __tablename__ = "slide_designs"

    slide_id: Mapped[int] = mapped_column(
        ForeignKey("slides.id", ondelete="CASCADE"), primary_key=True
    )
    document_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class DesignerPreferences(Base):
    __tablename__ = "designer_preferences"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    tag_styles_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
