from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, JSON, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class VerificationChecklist(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "verification_checklists"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    verifier_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    overall_outcome: Mapped[str] = mapped_column(String(32), default="IN_REVIEW", nullable=False)
    completed_checks: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    total_checks: Mapped[int] = mapped_column(SmallInteger, default=11, nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VerificationItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "verification_items"
    __table_args__ = (UniqueConstraint("checklist_id", "check_code"),)

    checklist_id: Mapped[str] = mapped_column(ForeignKey("verification_checklists.id", ondelete="CASCADE"), nullable=False)
    check_code: Mapped[str] = mapped_column(String(64), nullable=False)
    check_label: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    checked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OperationalException(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "operational_exceptions"
    __table_args__ = (UniqueConstraint("tenant_id", "exception_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    exception_code: Mapped[str] = mapped_column(String(40), nullable=False)
    exception_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="MEDIUM", nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    assigned_to_emp_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    escalated_to_emp_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    ageing_days: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AuditLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "audit_logs"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    old_values: Mapped[dict | None] = mapped_column(JSON)
    new_values: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
