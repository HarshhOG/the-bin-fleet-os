from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Index, JSON, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SystemConfigVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Versioned, effective-dated Admin configuration store for all business rules."""

    __tablename__ = "system_config_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "config_group", "config_key", "version_no"),
        Index("ix_sys_cfg_lookup", "tenant_id", "config_group", "config_key", "effective_from"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    config_group: Mapped[str] = mapped_column(String(64), nullable=False)
    config_key: Mapped[str] = mapped_column(String(80), nullable=False)
    version_no: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_value_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    previous_value_json: Mapped[dict | None] = mapped_column(JSON)
    change_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
