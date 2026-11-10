"""Test calls from Setup: Keevah rings a number through the organisation's own line (services/test_calls.py).

People with setup.run test the organisation in the path (Owners, Admins and operators). Others can't.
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

from backend.dependencies import get_db, org_scope
from backend.models import TestCall
from backend.permissions import Cap
from backend.schemas.common import STRICT_INPUT
from backend.services import test_calls
from backend.services.scope import OrgScope

SETUP = org_scope(Cap.SETUP_RUN)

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
    body: TestCallRequest, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), scope: OrgScope = Depends(SETUP),
):
    test = test_calls.start(db, scope, body.target, request=request)
    background.add_task(test_calls.run, test.id, db.get_bind())
    return test


@router.get("/{tenant_id}/test-calls", response_model=list[TestCallOut])
def list_test_calls(
    limit: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db), scope: OrgScope = Depends(SETUP),
):
    tenant = scope.tenant
    # Setup's tests only: a waiting audio test is shown on its own page.
    return db.scalars(select(TestCall).where(TestCall.tenant_id == tenant.id, TestCall.purpose.is_(None))
                      .order_by(TestCall.created_at.desc(), TestCall.id.desc()).limit(limit)).all()


@router.get("/{tenant_id}/test-calls/{test_id}", response_model=TestCallOut)
def get_test_call(
    test_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(SETUP),
):
    tenant = scope.tenant
    test = db.get(TestCall, test_id)
    if test is None or test.tenant_id != tenant.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test call not found")
    return test
