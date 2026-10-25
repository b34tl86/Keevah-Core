"""Turn off someone's two-step sign-in from the server, when nobody who could do it in the app can sign in.

For example: two-step sign-in is required for admins, and the only super admin lost their phone and their
recovery codes. The person is signed out everywhere and, if the policy requires it, sets two-step up again at
their next sign-in. Recorded in the audit log as done from the server.

Usage (from the project root, with the same .env as the backend):  python -m scripts.reset_two_step someone@example.com
"""
import sys


def reset(db, email: str) -> bool:
    """True if the account had two-step sign-in and it's now off; False if there was nothing to do."""
    from sqlalchemy import select

    from backend.models import User
    from backend.services import audit_service, security_mail, session_service, two_step

    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise LookupError(f"No account uses {email}")
    if not two_step.is_enrolled(db, user):
        return False
    two_step.disable(db, user)
    session_service.revoke_all_sessions(db, user)
    audit_service.record(db, "user.two_step_reset", tenant_id=user.tenant_id, target_type="user", target_id=user.id,
                         details={"email": user.email, "by": "server command"})
    db.commit()
    security_mail.notify(db, None, user.email, security_mail.TWO_STEP_RESET)
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    from backend.database import Base, SessionLocal, engine, run_migrations

    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        try:
            done = reset(db, argv[0])
        except LookupError as exc:
            print(exc, file=sys.stderr)
            return 1
    print("Two-step sign-in turned off; they're signed out everywhere." if done
          else "That account doesn't use two-step sign-in. Nothing changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
