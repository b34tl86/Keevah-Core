from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    action: str
    outcome: str
    actor_id: int | None
    actor_email: str | None
    actor_role: str | None = None
    tenant_id: int | None
    subject: str | None
    target_type: str | None
    target_id: str | None
    ip: str | None
    details: dict


class AuditEventPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    page: int
    page_size: int


class PersonActivityOut(BaseModel):
    user_id: int
    email: str
    name: str
    last_sign_in: datetime | None
    last_active: datetime | None
