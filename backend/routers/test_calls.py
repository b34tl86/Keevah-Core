"""Test calls from Setup: Keevah rings a number through the organisation's own line (services/test_calls.py).

Admins test their own organisation; a super admin names one in the path. Viewers can't.
"""
from datetime import datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    status,
)
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import ADMIN_ROLES, get_db, require_role
from backend.models import TestCall, User
from backend.routers.tenants import get_tenant_in_scope
from backend.schemas.common import STRICT_INPUT
from backend.services import test_calls

router = APIRouter(prefix="/api/tenants", tags=["test-calls"])


class TestCallRequest(BaseModel):
    __test__ = False
    model_config = STRICT_INPUT

    # "+" and 2-20 digits; checked by test_calls.start, which says so plainly.
    target: Annotated[str, StringConstraints(max_length=32)]


class TestCallOut(BaseModel):
    """What the Setup card shows. Never the token or its digest."""

    __test__ = False
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str  # checking | ringing | answered | talking | finished | no_answer | failed
    detail: str | None
    target: str
    created_at: datetime
    updated_at: datetime
    call_log_id: int | None


@router.post("/{tenant_id}/test-calls", response_model=TestCallOut, status_code=status.HTTP_202_ACCEPTED)
def request_test_call(
    tenant_id: int, body: TestCallRequest, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    test = test_calls.start(db, tenant, user, body.target, request=request)
    background.add_task(test_calls.run, test.id, db.get_bind())
    return test


@router.get("/{tenant_id}/test-calls", response_model=list[TestCallOut])
def list_test_calls(
    tenant_id: int, limit: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    return db.scalars(select(TestCall).where(TestCall.tenant_id == tenant.id)
                      .order_by(TestCall.created_at.desc(), TestCall.id.desc()).limit(limit)).all()


@router.get("/{tenant_id}/test-calls/{test_id}", response_model=TestCallOut)
def get_test_call(
    tenant_id: int, test_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    test = db.get(TestCall, test_id)
    if test is None or test.tenant_id != tenant.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test call not found")
    return test
