"""Create an organisation from the server, before anyone has signed in: the installer's first organisation.

Reads one JSON object on standard input: the fields the dashboard's New organisation form sends (TenantCreate), plus
"asterisk_trunk" and "asterisk_context", the phone wiring a super admin enters in Reception settings. Prints the
organisation's ID. An organisation that already has the subdomain is left as it is, and its ID is printed.
Recorded in the audit log as done from the server.

Usage (from the project root, with the same .env as the backend):  python -m scripts.create_org < organisation.json
"""
import json
import sys

WIRING_FIELDS = ("asterisk_trunk", "asterisk_context")


def _plain(exc) -> str:
    return "; ".join(f"{'.'.join(str(part) for part in error['loc']) or 'organisation'}: {error['msg']}"
                     for error in exc.errors())


def create(db, data: dict) -> tuple[int, bool]:
    """(the organisation's ID, whether it was created now). A ValueError says in plain words what's wrong."""
    from pydantic import TypeAdapter, ValidationError
    from sqlalchemy import select

    from backend.models import Tenant
    from backend.schemas.tenant import TenantCreate, WiringName
    from backend.services import audit_service, org_erasure
    from backend.services.crypto import encrypt_value

    fields = dict(data)
    wiring = {field: fields.pop(field, None) or None for field in WIRING_FIELDS}
    try:
        body = TenantCreate.model_validate(fields)
    except ValidationError as exc:
        raise ValueError(_plain(exc)) from None
    for field, value in wiring.items():
        try:
            TypeAdapter(WiringName | None).validate_python(value)
        except ValidationError:
            raise ValueError(f"{field}: use letters, digits, _ . and - only, up to 64.") from None

    existing = db.scalar(select(Tenant.id).where(Tenant.subdomain == body.subdomain))
    if existing is not None:
        return existing, False
    for field, value in wiring.items():
        if value and db.scalar(select(Tenant.id).where(getattr(Tenant, field) == value)):
            raise ValueError(f"Another organisation already uses {value}.")

    tenant = Tenant(**body.model_dump(exclude={"ami_password"}), ami_password_enc=encrypt_value(body.ami_password),
                    id=org_erasure.next_tenant_id(db), **wiring)  # never a removed organisation's id
    db.add(tenant)
    db.flush()
    audit_service.record(db, "tenant.created", tenant_id=tenant.id, target_type="tenant", target_id=tenant.id,
                         details={"name": tenant.name, "subdomain": tenant.subdomain, "by": "server command"})
    db.commit()
    return tenant.id, True


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"Not JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("Expected one JSON object.", file=sys.stderr)
        return 2
    from backend.database import Base, SessionLocal, engine, run_migrations

    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        try:
            tenant_id, created = create(db, data)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if not created:
        print(f"An organisation already has the subdomain {data.get('subdomain')} (ID {tenant_id}); "
              "its settings are unchanged.", file=sys.stderr)
    print(tenant_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
