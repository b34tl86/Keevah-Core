"""Appointment booking in the dashboard (issue #39).

Settings → Calendar apps (operators): the server's Google and Microsoft OAuth apps. Settings → Appointments
(Cap.APPOINTMENTS_MANAGE): connected calendars and booking settings. Appointments (Cap.APPOINTMENTS_VIEW): what Keeva booked.
"""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_current_session, get_db, org_scope, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import Appointment, CallLog, CalendarConnection, Tenant, User, UserSession
from backend.permissions import Cap
from backend.services import audit_service
from backend.services.calendar import apps, connections
from backend.services.calendar import settings as booking_settings
from backend.services.call_service import CallLogFilters, get_call_log, scoped_query
from backend.services.errors import field_error
from backend.services.scope import OrgScope

router = APIRouter(tags=["appointments"])
MANAGE = org_scope(Cap.APPOINTMENTS_MANAGE)
CONNECT_LIMIT = "10/minute"  # each one starts a sign-in at Google or Microsoft
WRITE_LIMIT = "30/minute"


# ------------------------------------------------------------------ platform: the OAuth apps

@router.get("/api/system/calendar-apps", response_model=apps.CalendarAppsOut)
def read_calendar_apps(request: Request, db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return apps.state(db, request)


@router.put("/api/system/calendar-apps", response_model=apps.CalendarAppsOut)
@limiter.limit(WRITE_LIMIT)
def update_calendar_apps(body: apps.CalendarAppsUpdate, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(platform_operator)):
    try:
        changed = apps.save(db, body, user)
    except apps.MissingSecret as exc:
        raise field_error(f"{exc.provider}.client_secret", "Enter the client secret for this client ID.", 422) from None
    audit_service.record(db, "calendar.apps_updated", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request, details={"providers": changed})  # never the secrets
    db.commit()
    return apps.state(db, request)


# ------------------------------------------------------------------ organisation: calendars

class CalendarOut(BaseModel):
    id: int
    provider: str
    owner_kind: str
    owner_name: str | None
    label: str
    account: str | None
    status: str
    created_at: datetime
    created_by: str | None


class CalendarsOut(BaseModel):
    providers: dict[str, bool]
    owners: dict[str, list[str]]
    calendars: list[CalendarOut]


class ConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["google", "microsoft"]
    owner_kind: Literal["organisation", "department", "person"] = "organisation"
    owner_name: str | None = Field(None, max_length=80)
    reconnect_id: int | None = None


class FinishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str = Field(max_length=200)
    code: str | None = Field(None, max_length=4000, repr=False)
    error: str | None = Field(None, max_length=200)


def _calendar_out(conn: CalendarConnection, tenant: Tenant | None) -> CalendarOut:
    return CalendarOut(id=conn.id, provider=conn.provider, owner_kind=conn.owner_kind, owner_name=conn.owner_name,
                       label=connections.label(conn, tenant), account=conn.account, status=conn.status,
                       created_at=conn.created_at, created_by=conn.created_by)


@router.get("/api/tenants/{tenant_id}/calendars", response_model=CalendarsOut)
def list_calendars(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    return CalendarsOut(providers=apps.configured(db), owners=connections.owners(scope.tenant),
                        calendars=[_calendar_out(c, scope.tenant) for c in connections.listed(db, scope.tenant_id)])


@router.post("/api/tenants/{tenant_id}/calendars/connect")
@limiter.limit(CONNECT_LIMIT)
def connect_calendar(body: ConnectIn, request: Request, db: Session = Depends(get_db),
                     scope: OrgScope = Depends(MANAGE),
                     signed_in: tuple[User, UserSession] = Depends(get_current_session)):
    try:
        url = connections.start(db, scope.tenant, scope.user, signed_in[1].id, provider=body.provider,
                                owner_kind=body.owner_kind, owner_name=body.owner_name,
                                reconnect_id=body.reconnect_id, redirect_uri=apps.redirect_uri(request))
    except connections.ConnectError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    db.commit()
    return {"authorize_url": url}


@router.post("/api/calendars/oauth/finish")
@limiter.limit(CONNECT_LIMIT)
async def finish_connecting(body: FinishIn, request: Request, db: Session = Depends(get_db),
                            signed_in: tuple[User, UserSession] = Depends(get_current_session)):
    """The dashboard's /calendar/callback page, back from Google or Microsoft. The state names the organisation; it
    must have been started by this person in this browser session."""
    user, session = signed_in
    request.state.user_id = user.id
    try:
        conn = await connections.finish(db, user, session.id, body.state, body.code, body.error)
    except connections.ConnectError as exc:
        audit_service.record(db, "calendar.connect_failed", tenant_id=None, actor=user,
                             actor_role="super_admin" if user.is_super_admin else None, request=request,
                             outcome="failure", details={"detail": str(exc)[:200]})
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    return {"tenant_id": conn.tenant_id, "calendar": _calendar_out(conn, db.get(Tenant, conn.tenant_id))}


@router.delete("/api/tenants/{tenant_id}/calendars/{calendar_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(WRITE_LIMIT)
async def disconnect_calendar(calendar_id: int, request: Request, db: Session = Depends(get_db),
                              scope: OrgScope = Depends(MANAGE)):
    conn = connections.find(db, scope.tenant_id, calendar_id)
    if conn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Calendar not found")
    details = {"provider": conn.provider, "label": connections.label(conn, scope.tenant), "account": conn.account}
    # Appointment types booking into it book nowhere now, until another calendar is chosen.
    value = booking_settings.stored(db, scope.tenant_id)
    if any(t.calendar_id == calendar_id for t in value.types):
        for kind in value.types:
            if kind.calendar_id == calendar_id:
                kind.calendar_id = None
        booking_settings.save(db, scope.tenant, value)
    await connections.disconnect(db, conn)
    audit_service.record_in(db, scope, "calendar.disconnected", request=request, target_type="calendar",
                            target_id=calendar_id, details=details)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ organisation: booking settings

@router.get("/api/tenants/{tenant_id}/appointment-settings", response_model=booking_settings.AppointmentSettingsOut)
def read_booking_settings(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    return booking_settings.out(db, scope.tenant)


@router.put("/api/tenants/{tenant_id}/appointment-settings", response_model=booking_settings.AppointmentSettingsOut)
@limiter.limit(WRITE_LIMIT)
def update_booking_settings(body: booking_settings.AppointmentSettingsIn, request: Request,
                            db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    before = booking_settings.stored(db, scope.tenant_id).model_dump()
    try:
        value = booking_settings.save(db, scope.tenant, body)
    except booking_settings.SettingsProblem as exc:
        raise field_error(exc.field, str(exc), 422) from None
    after = value.model_dump()
    changed = sorted(k for k in after if after[k] != before.get(k))
    audit_service.record_in(db, scope, "appointments.settings_updated", request=request, target_type="tenant",
                            target_id=scope.tenant_id, details={"changed": changed, "enabled": value.enabled,
                                                                "types": [t.name for t in value.types]})
    db.commit()
    return booking_settings.out(db, scope.tenant, value)


# ------------------------------------------------------------------ appointments

class AppointmentOut(BaseModel):
    id: int
    type_name: str
    start_at: datetime
    end_at: datetime
    time_zone: str
    caller_name: str | None
    caller_number: str | None
    caller_email: str | None
    notes: str | None
    status: str
    provider: str
    calendar_label: str | None
    call_id: int | None
    call_uuid: str | None
    created_at: datetime
    history: list[dict]


class AppointmentPage(BaseModel):
    items: list[AppointmentOut]
    total: int
    page: int
    page_size: int


@router.get("/api/appointments", response_model=AppointmentPage)
def list_appointments(
    when: Literal["upcoming", "past", "all"] = "upcoming",
    call_id: int | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.APPOINTMENTS_VIEW)),
):
    """The bookings Keeva made. Someone limited to some departments sees those made on calls they can see."""
    query = select(Appointment).where(Appointment.tenant_id == scope.tenant_id)
    if call_id is not None:
        call = get_call_log(db, scope, call_id, "Call not found")
        if not call.call_uuid:
            return AppointmentPage(items=[], total=0, page=page, page_size=page_size)
        query = query.where(or_(Appointment.call_uuid == call.call_uuid,
                                cast(Appointment.history, String).like(f'%"{call.call_uuid}"%')))
    if scope.departments is not None:
        visible = scoped_query(scope, CallLogFilters()).with_only_columns(CallLog.call_uuid)
        query = query.where(Appointment.call_uuid.in_(visible))
    now = utcnow()
    if when == "upcoming":
        query = query.where(Appointment.status == "booked", Appointment.end_at >= now).order_by(Appointment.start_at)
    elif when == "past":
        query = query.where(Appointment.start_at < now).order_by(Appointment.start_at.desc())
    else:
        query = query.order_by(Appointment.start_at.desc())
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = list(db.scalars(query.offset((page - 1) * page_size).limit(page_size)))
    uuids = {a.call_uuid for a in rows if a.call_uuid}
    calls = dict(db.execute(select(CallLog.call_uuid, CallLog.id).where(
        CallLog.tenant_id == scope.tenant_id, CallLog.call_uuid.in_(uuids))).all()) if uuids else {}
    items = [AppointmentOut(
        id=a.id, type_name=a.type_name, start_at=a.start_at, end_at=a.end_at, time_zone=a.time_zone,
        caller_name=a.caller_name, caller_number=a.caller_number, caller_email=a.caller_email, notes=a.notes,
        status=a.status, provider=a.provider, calendar_label=a.calendar_label, call_id=calls.get(a.call_uuid),
        call_uuid=a.call_uuid, created_at=a.created_at, history=list(a.history or [])) for a in rows]
    return AppointmentPage(items=items, total=total or 0, page=page, page_size=page_size)
