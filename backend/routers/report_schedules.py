"""Scheduled report emails (Project 3): make, change, pause, resume, send now and delete a schedule.

The prefix is its own, so POST /api/reports/{key} never takes these paths. The organisation comes from ?tenant_id=
through org_scope (no all-organisations view). Every {schedule_id} route reaches its schedule through own_schedule,
so someone else's schedule is a 404, and every answer passes the caller's scope to schedule_out.
"""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.permissions import Cap
from backend.schemas.report_schedules import (
    RecipientOptions,
    ScheduleChange,
    ScheduleCreate,
    ScheduleOut,
)
from backend.services.reports import schedules, templates
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/report-schedules", tags=["report-schedules"])

SCHEDULE = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_SCHEDULE)  # no allow_platform: one organisation always


@router.get("", response_model=list[ScheduleOut])
def list_schedules(template_id: int | None = None, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(SCHEDULE)) -> list[ScheduleOut]:
    return [schedules.schedule_out(db, s, scope) for s in schedules.list_own(db, scope, template_id)]


@router.post("", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(body: ScheduleCreate, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(SCHEDULE)) -> ScheduleOut:
    return schedules.schedule_out(db, schedules.create(db, scope, body), scope)


@router.get("/recipients", response_model=RecipientOptions)
def recipients(template_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SCHEDULE)) -> RecipientOptions:
    template = templates.visible_template(db, scope, template_id)  # 404 for one the person can't see
    return schedules.recipient_options(db, scope, template)


@router.put("/{schedule_id}", response_model=ScheduleOut)
def change_schedule(schedule_id: int, body: ScheduleChange, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(SCHEDULE)) -> ScheduleOut:
    schedule = schedules.own_schedule(db, scope, schedule_id)
    return schedules.schedule_out(db, schedules.change(db, scope, schedule, body), scope)


@router.post("/{schedule_id}/pause", response_model=ScheduleOut)
def pause_schedule(schedule_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SCHEDULE)) -> ScheduleOut:
    schedule = schedules.own_schedule(db, scope, schedule_id)
    if schedule.status == "active":  # one already paused keeps its reason, with no second line
        schedules.pause(db, schedule, "by_owner", actor=scope.user, actor_role=scope.actor_role)
        db.commit()
        db.refresh(schedule)
    return schedules.schedule_out(db, schedule, scope)


@router.post("/{schedule_id}/resume", response_model=ScheduleOut)
def resume_schedule(schedule_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SCHEDULE)) -> ScheduleOut:
    schedule = schedules.own_schedule(db, scope, schedule_id)
    return schedules.schedule_out(db, schedules.resume(db, scope, schedule, utcnow()), scope)


@router.post("/{schedule_id}/send-now", status_code=status.HTTP_202_ACCEPTED)
def send_now(schedule_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SCHEDULE)) -> dict:
    schedule = schedules.own_schedule(db, scope, schedule_id)
    schedules.request_send_now(db, scope, schedule, utcnow())
    return {"queued": True}


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SCHEDULE)) -> Response:
    schedules.delete(db, scope, schedules.own_schedule(db, scope, schedule_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
