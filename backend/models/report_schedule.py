"""Scheduled report emails (Project 3): the schedule, who it goes to, and each time it ran.

A schedule belongs to its template, the organisation, the person who set it up and their membership there, and goes
when any of those goes. A recipient row goes with the schedule or the member. Runs hold counts and reasons, never
caller data. owner_membership_id is None only for an operator.
"""
from datetime import date, datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class ReportSchedule(Base):
    __tablename__ = "report_schedules"
    __table_args__ = (Index("ix_report_schedules_due", "status", "next_run_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("report_templates.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    owner_membership_id: Mapped[int | None] = mapped_column(ForeignKey("memberships.id", ondelete="CASCADE"))  # None: an operator
    every: Mapped[str] = mapped_column(String(5))  # day | week | month
    at: Mapped[str] = mapped_column(String(5))  # "HH:MM" in the organisation's time zone
    weekday: Mapped[int] = mapped_column(default=0)  # 0 = Monday; used when every is week
    monthday: Mapped[int] = mapped_column(default=1)  # used when every is month
    delivery: Mapped[str] = mapped_column(String(10), default="link")  # link | attachment
    format: Mapped[str] = mapped_column(String(4), default="pdf")  # the attachment's format
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | paused
    paused_reason: Mapped[str | None] = mapped_column(String(32), default=None)  # why it stopped, in a code
    template_version: Mapped[int]  # the template's version this schedule was made or last confirmed against
    consecutive_failures: Mapped[int] = mapped_column(default=0)  # runs in a row that sent nothing
    next_run_at: Mapped[datetime | None] = mapped_column(default=None)  # UTC; None while paused
    send_now_at: Mapped[datetime | None] = mapped_column(default=None)  # when "Send now" was last used (rate limit)
    last_run_at: Mapped[datetime | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class ReportScheduleRecipient(Base):
    __tablename__ = "report_schedule_recipients"
    __table_args__ = (UniqueConstraint("schedule_id", "membership_id", name="uq_report_schedule_recipients"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("report_schedules.id", ondelete="CASCADE"), index=True)
    membership_id: Mapped[int] = mapped_column(ForeignKey("memberships.id", ondelete="CASCADE"), index=True)  # removed with the member


class ReportScheduleRun(Base):
    __tablename__ = "report_schedule_runs"
    __table_args__ = (
        # One scheduled run per period; "Send now" runs are not counted.
        Index("uq_report_schedule_runs_period", "schedule_id", "period_first_day", unique=True,
              sqlite_where=text("manual = 0")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("report_schedules.id", ondelete="CASCADE"), index=True)
    period_first_day: Mapped[date]  # the report's first day, in the organisation's time zone
    period_last_day: Mapped[date]
    intended_at: Mapped[datetime]  # UTC time the run was due
    manual: Mapped[bool] = mapped_column(default=False)  # started by "Send now"
    status: Mapped[str] = mapped_column(String(10))  # sending | sent | skipped | failed
    reason: Mapped[str | None] = mapped_column(String(32), default=None)
    sent: Mapped[int] = mapped_column(default=0)  # recipients emailed
    skipped: Mapped[int] = mapped_column(default=0)  # recipients left out (no access, no address)
    failed: Mapped[int] = mapped_column(default=0)  # recipients the email could not reach
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
