"""Saved report templates (a ready-made report with its filters and sort) and who they are shared with.

A template belongs to the organisation, the person who saved it and their membership there, and goes when any of
those goes. tenant_id and owner_membership_id are None only for an operator's all-organisations template, which is
private by rule. A share names a role or a department, never both; it has no tenant_id and goes with its template.
"""
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow
from backend.models.user import User


class ReportTemplate(Base):
    __tablename__ = "report_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    owner_membership_id: Mapped[int | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="CASCADE"), index=True)  # None: an operator
    name: Mapped[str] = mapped_column(String(80))
    report_key: Mapped[str] = mapped_column(String(40))
    filters: Mapped[dict] = mapped_column(JSON, default=dict)  # ReportFilters JSON, defaults and tenant_id left out
    sort: Mapped[str | None] = mapped_column(String(40))
    desc: Mapped[bool] = mapped_column(default=True)
    # A custom report's CustomDefinition JSON (Project 5); None for a ready-made report
    definition: Mapped[dict | None] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(default=1)  # +1 on every change; Project 3 pauses schedules on it
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)

    shares: Mapped[list["ReportTemplateShare"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin")
    owner: Mapped[User] = relationship()


class ReportTemplateShare(Base):
    __tablename__ = "report_template_shares"
    __table_args__ = (
        CheckConstraint("(role_id IS NULL) <> (department IS NULL)", name="ck_report_template_shares_one_kind"),
        UniqueConstraint("template_id", "role_id", name="uq_report_template_shares_role"),
        UniqueConstraint("template_id", "department", name="uq_report_template_shares_department"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("report_templates.id", ondelete="CASCADE"), index=True)
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
    department: Mapped[str | None] = mapped_column(String(64))  # a key of Tenant.department_extensions
