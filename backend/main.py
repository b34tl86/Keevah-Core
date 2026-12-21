import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from backend import log_safety, models  # noqa: F401  (models registers the tables)
from backend.config import settings
from backend.database import Base, SessionLocal, engine, run_migrations
from backend.middleware.body_limit import BodyLimit
from backend.middleware.csrf import CSRFMiddleware
from backend.middleware.rate_limit import attach_to_app
from backend.middleware.security_headers import SecurityHeadersMiddleware
from backend.routers import backups as backups_router
from backend.routers import call_blocking as call_blocking_router
from backend.routers import caller_data as caller_data_router
from backend.routers import (
    account,
    alerts,
    appointments,
    audit,
    auth,
    branding,
    call_logs,
    contacts,
    dashboard,
    first_run,
    guide,
    imports,
    integrations,
    internal,
    internal_booking,
    invites,
    knowledge,
    live_calls,
    members,
    password_reset,
    public_api,
    recordings,
    report_schedules,
    report_templates,
    reports,
    roles,
    signin_page,
    system,
    tenants,
    test_calls,
    updates,
    usage,
    users,
    voices,
    waiting_audio,
)
from backend.services import (
    ai_notice,
    asterisk_config,
    brand_fonts,
    call_facts,
    call_recording,
    call_tally,
    caller_numbers,
    contacts_caps_backfill,
    contacts_csv,
    guide_caps_backfill,
    identity,
    membership_backfill,
    return_call_listener,
    return_calls,
    transfer_notes,
)
from backend.services import roles as role_service
from backend.services import alerts as alert_service
from backend.services import updates as update_service
from backend.services.alerts import AlertEngine, monitors
from backend.services.backup import restore as backup_restore
from backend.services.backup import runner as backups
from backend.services.knowledge import jobs as knowledge_jobs
from backend.services.reports import export_jobs, schedules
from backend.services.reports.worker import render_pool
from backend.services.retention import purge_once
from backend.services.scheduler import Job, scheduler
from backend.services.test_calls import jobs as test_call_jobs
from backend.services import webhooks
from backend.spa import register_spa

# Before the app starts: keys and passwords are taken out of every log line, and the level is LOG_LEVEL's (INFO).
log_safety.configure(settings)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        call_tally.backfill(db)
        call_facts.backfill(db)  # once: department, person and after-hours on calls from before Reports
        membership_backfill.backfill(db)  # once: everyone into a membership of their organisation
        role_service.backfill(db)  # the built-in roles, and every membership pointing at its role row
        contacts_caps_backfill.backfill(db)  # once: custom roles that could dial out keep the contact list
        guide_caps_backfill.backfill(db)  # once: custom roles get About Keevah and Ask for help
        transfer_notes.backfill(db)  # once (#74): department notes addresses move to the people they belong to
        asterisk_config.sync(db)  # Asterisk's trunks and routes match the organisations, even after a restore
        backup_restore.report_outcome(db)  # a restore the helper finished: audited in the restored database
    identity.server_id()  # made on first start, kept in the identity folder (never backed up)
    scheduler.add(Job("retention", lambda: purge_once(SessionLocal), every=timedelta(hours=1)))
    # Call recordings past their organisation's keep days, and files no call links to any more (#32).
    scheduler.add(Job("recording_retention", lambda: call_recording.purge_expired(SessionLocal),
                      every=timedelta(days=1)))
    alert_engine = AlertEngine(SessionLocal)
    for job in monitors.jobs(alert_engine, SessionLocal):
        scheduler.add(job)
    for job in backups.jobs(SessionLocal):
        scheduler.add(job)
    for job in test_call_jobs(SessionLocal):
        scheduler.add(job)
    for job in update_service.jobs(SessionLocal):  # only where the installer set the updater up
        scheduler.add(job)
    for job in ai_notice.jobs(SessionLocal):  # every active organisation's notice recorded at start-up, then hourly
        scheduler.add(job)
    for job in webhooks.jobs(SessionLocal):  # sending webhook events: only where the timed jobs run
        scheduler.add(job)
    for job in export_jobs.jobs(SessionLocal):  # background downloads: expired files and old rows go hourly
        scheduler.add(job)
    for job in return_calls.jobs(SessionLocal):  # missed outbound calls older than 72 hours go hourly (#58)
        scheduler.add(job)
    # every call's number in E.164, in batches (old calls, and all again after a country-code change); index last
    scheduler.add(Job("caller_numbers", lambda: caller_numbers.run(SessionLocal), every=caller_numbers.JOB_EVERY))
    exports_task = schedules_task = return_calls_supervisor = return_calls_task = None
    holds_lock = await scheduler.start()
    if holds_lock:
        alert_service.install(alert_engine)  # only the process that runs the timed jobs sends alerts
        knowledge_jobs.resume_interrupted(engine)  # likewise once: reads the last run left unfinished
    try:
        if holds_lock:  # background downloads: likewise one process only, so builds run one at a time
            render_pool.start()  # inside the try, so the finally always stops it
            try:
                export_jobs.recover_interrupted(SessionLocal)
            except Exception:  # never stops the start; the worker fails anything still running before it claims
                log.exception("Couldn't recover the downloads a restart interrupted")
            exports_task = asyncio.create_task(export_jobs.work(SessionLocal, render_pool))
            # scheduled report emails: only where the timed jobs run, building through the same pool
            schedules_task = asyncio.create_task(schedules.work(SessionLocal, render_pool))
            # the missed outbound calls: one phone-system connection per organisation, only where the timed jobs run
            return_calls_supervisor = return_call_listener.Supervisor(SessionLocal)
            return_calls_task = asyncio.create_task(return_calls_supervisor.run())
        yield
    finally:
        alert_service.install(None)
        # The phone-system connections log off before the lock is let go, so a new lock holder can sign in at once
        if return_calls_task is not None:
            return_calls_task.cancel()
            try:
                await return_calls_task
            except asyncio.CancelledError:
                pass
            except Exception:
                log.exception("The return-call supervisor failed while stopping")
            try:
                await return_calls_supervisor.stop()
            except Exception:
                log.exception("The return-call listeners failed while stopping")
        # The downloads and scheduled emails end before the pool stops (T4), and before the lock is let go: another
        # process may take it, and start its own, at once
        try:
            for task in (schedules_task, exports_task):
                if task is not None:
                    task.cancel()
                    try:  # each on its own: one failing on its way out never skips the other or the pool
                        await task
                    except asyncio.CancelledError:
                        pass
                    except Exception:
                        log.exception("A background task failed while stopping")
        finally:
            render_pool.stop()
        await scheduler.stop()


def create_app() -> FastAPI:
    prod = settings.is_production
    app = FastAPI(
        title="Keevah",
        lifespan=lifespan,
        docs_url=None if prod else "/docs",
        redoc_url=None,
        openapi_url=None if prod else "/openapi.json",
    )

    # add_middleware prepends: the last one added runs first (outermost).
    attach_to_app(app)
    app.add_middleware(CSRFMiddleware, secure=settings.cookies_secure)
    app.add_middleware(BodyLimit)  # report bodies (a list of caller numbers): before CSRF, inside the headers
    # List uploads: a 1 MB file plus room for the multipart framing, refused before the form is parsed.
    app.add_middleware(BodyLimit, pattern=r"/api/tenants/[^/]+/imports/", max_bytes=imports.MAX_BODY,
                       detail=imports.TOO_BIG)
    # Contact lists (#68): a 1 MB file plus the framing, likewise.
    app.add_middleware(BodyLimit, pattern=r"/api/tenants/[^/]+/contacts/import$",
                       max_bytes=contacts_csv.MAX_BYTES + 64 * 1024, detail="The file is over 1 MB.")
    # Font uploads (#22): a 500 KB file plus the framing, likewise.
    app.add_middleware(BodyLimit, pattern=r"/api/tenants/[^/]+/branding/font/", max_bytes=brand_fonts.MAX_BODY,
                       detail=brand_fonts.TOO_BIG)
    # Ask for help (#62): a question and the conversation so far, refused unread when over 40 KB.
    app.add_middleware(BodyLimit, prefix="/api/guide", max_bytes=guide.MAX_BODY, detail=guide.TOO_BIG)
    app.add_middleware(SecurityHeadersMiddleware, hsts=prod)

    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(password_reset.router)
    app.include_router(first_run.router)
    app.include_router(invites.router)
    app.include_router(tenants.router)
    app.include_router(test_calls.router)
    app.include_router(waiting_audio.router)
    app.include_router(branding.router)
    app.include_router(users.router)
    app.include_router(members.router)
    app.include_router(imports.router)
    app.include_router(roles.router)
    app.include_router(voices.router)
    app.include_router(call_logs.router)
    app.include_router(recordings.router)
    app.include_router(internal.router)
    app.include_router(internal_booking.router)
    app.include_router(dashboard.router)
    app.include_router(live_calls.router)
    app.include_router(audit.router)
    app.include_router(system.router)
    app.include_router(backups_router.router)
    app.include_router(updates.router)
    app.include_router(contacts.router)
    app.include_router(knowledge.router)
    app.include_router(usage.router)
    app.include_router(alerts.router)
    app.include_router(appointments.router)
    app.include_router(call_blocking_router.router)
    app.include_router(integrations.router)
    app.include_router(public_api.router)
    app.include_router(caller_data_router.router)
    app.include_router(report_templates.router)  # before reports: POST /api/reports/templates is not a report key
    app.include_router(reports.router)
    app.include_router(report_schedules.router)
    app.include_router(guide.router)
    app.include_router(signin_page.router)  # /o/<short name>/theme.css and the rest, before the dashboard's pages

    # Last: the React dashboard answers every path the API routers didn't.
    register_spa(app)
    return app


app = create_app()
