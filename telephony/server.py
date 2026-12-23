"""Telephony service entry point:  python -m telephony.server

Listens (loopback only) for Asterisk:
  FastAGI     FASTAGI_HOST:FASTAGI_PORT          call registration
  AudioSocket AUDIOSOCKET_HOST:AUDIOSOCKET_PORT  bidirectional call audio
"""
import asyncio
import logging
import re
import signal
import sys
from contextlib import suppress
from logging.handlers import RotatingFileHandler
from pathlib import Path

from backend import log_safety
from backend.config import Settings, settings
from backend.services.ami_service import AmiClient
from telephony.backend_client import BackendClient
from telephony.consult import ConsultContext, make_consult_bridge
from telephony.gemini_audio_bridge import (
    Connector,
    GeminiLiveBridge,
    build_meeting_tools,
    build_system_instruction,
    build_tools,
    checked_return_call,
    gemini_connector,
    opening_turn,
)
from telephony.language import LanguageTracker
from telephony.hours import available_departments, office_note, office_status
from telephony.rooms import AsteriskRooms
from telephony.service import TelephonyService
from telephony.staff_calls import exact, match_call
from telephony.summary import Generator, gemini_generator, summarize_call, summarize_meeting
from telephony.warm_transfer import AsteriskTransferer

log = logging.getLogger("telephony")
NOTES_MAX_RESUMES = 30  # Keeva's notes run up to four hours; Gemini moves a session on about every ten minutes


def pick_sales_department(departments: dict[str, str]) -> str | None:
    """The department callers are sent to for sales questions: "Sales" itself or a name with "sales" as a whole
    word first, so "After-sales" never beats "Sales"; otherwise any name containing it."""
    names = sorted(departments)
    for test in (lambda n: n.lower().strip() == "sales",
                 lambda n: "sales" in re.findall(r"[a-z0-9]+", n.lower()),
                 lambda n: "sales" in n.lower()):
        found = next((n for n in names if test(n)), None)
        if found:
            return found
    return None


def build_service(cfg: Settings = settings) -> TelephonyService:
    # The key comes with each call's settings (entered in the dashboard; .env's as the fallback), so a new key
    # applies from the next call. One connector per key, reused across calls.
    connectors: dict[str, Connector] = {}

    def api_key(config: dict | None) -> str:
        key = (config or {}).get("gemini_api_key") or cfg.gemini_api_key
        log_safety.remember(key)  # the dashboard's key, never shown in the telephony log
        return key

    def connector_for(config: dict | None) -> Connector:
        key = api_key(config)
        if key not in connectors:
            connectors[key] = gemini_connector(key)
        return connectors[key]

    def bridge_factory(config: dict) -> GeminiLiveBridge:
        connector = connector_for(config)
        hours, time_zone = config.get("opening_hours"), config.get("time_zone")
        # After hours only departments set to 24/7 or currently open custom hours can take transfers (#82).
        is_open = office_status(hours, time_zone).open
        departments = available_departments(
            config.get("department_extensions") or {},
            config.get("department_options") or {},
            hours,
            time_zone,
        )
        # At any hour the AI names the department the call is about, for reports, even when it can't transfer.
        note_departments = sorted(config.get("department_extensions") or {})
        staff = (config.get("staff_directory") or []) if is_open else []
        # Someone on the staff list calling from their extension: greeted by name at any hour, and offered dialling out
        # when the organisation allows it (the PIN, checked by the backend, decides whether anything is dialled).
        # Worked out in code, by the same rules as Test recognition in the dashboard; the AI is told the result.
        recognised = match_call(config, config.get("caller_number"), config.get("caller_name"))
        caller_staff = recognised.people
        dial_out = bool(config.get("dial_out_enabled")) and bool(caller_staff)
        contacts = (config.get("contacts") or []) if dial_out else []
        # ...and starting a meeting by phone (#57), with meetings on, but only on an exact caller ID (staff_calls.exact):
        # never a number's last digits or the caller ID name. The call checks it again before ringing anyone.
        meetings = bool(config.get("meetings_enabled")) and exact(recognised)
        knowledge = bool(config.get("has_knowledge"))
        booking = config.get("booking") or None  # appointment booking (issue #39), when the organisation set it up
        sales_department = pick_sales_department(departments)
        persona = f"{config['ai_persona_prompt'].strip()}\n\n{office_note(hours, time_zone, after_hours_departments=None if is_open else departments, department_options=config.get('department_options'))}"
        # The AI notice: its recording opened the call, or (missing) the AI says it first, word for word, asked to by
        # its first turn, with the caller held back until that turn is complete so it can't be talked over.
        notice_played = bool(config.get("notice_played"))
        notice_text = None if notice_played else config.get("ai_notice_text")
        says_notice = bool((notice_text or "").strip())
        # Notice frustrated callers (issue #42): on unless the organisation turned it off; an older backend sends none.
        frustration = bool(config.get("frustration_detection"))
        # A colleague missed-called this caller (#58): Keeva asks, and offers to put them through, at any hour. Never a
        # colleague calling from their extension.
        return_call = None if caller_staff else checked_return_call(config.get("return_call"))
        press_zero_dept = config.get("after_hours_press_zero_department")
        press_zero_after_hours = not is_open and bool(press_zero_dept and press_zero_dept in departments)
        return GeminiLiveBridge(
            connector, config.get("live_model") or cfg.gemini_live_model,  # chosen on the System page
            build_system_instruction(persona, config["tenant_name"], departments,
                                     caller_number=config.get("caller_number"),
                                     receptionist_name=config.get("receptionist_name"),
                                     press_zero=(is_open or press_zero_after_hours)
                                     and bool(config.get("press_zero_enabled"))
                                     and bool(config.get("ai_fallback_extension") or press_zero_after_hours),
                                     knowledge=knowledge, sales_department=sales_department,
                                     notice_played=notice_played, notice_text=notice_text, staff=staff,
                                     caller_staff=caller_staff, dial_out=dial_out, frustration=frustration,
                                     returning_caller=config.get("returning_caller"), booking=booking,
                                     note_departments=note_departments, return_call=return_call,
                                     meetings=meetings, name_sounds=config.get("name_sounds")),
            build_tools(departments, knowledge=knowledge, staff=staff, caller_staff=caller_staff, dial_out=dial_out,
                        contacts=contacts, frustration=frustration, booking=booking,
                        note_departments=note_departments, return_call=bool(return_call), meetings=meetings,
                        shared_caller=bool((config.get("returning_caller") or {}).get("shared"))),
            voice=config.get("ai_voice") or "Aoede",
            # A colleague's greeting is the opening turn itself, so it never depends on the AI following a rule.
            greeting=opening_turn(caller_staff, says_notice=says_notice),
            hold_caller_until_first_turn=says_notice,
            language=LanguageTracker(),  # the call's language, told to the model on every connection
            calm_vad=cfg.calm_vad,
        )

    def consult_bridge_factory(consult: ConsultContext) -> GeminiLiveBridge:
        # A warm transfer's colleague leg: the organisation's voice and live model, the consult instruction and its one
        # tool; never the persona, the AI notice or the knowledge base.
        return make_consult_bridge(connector_for(consult.settings), cfg.gemini_live_model, consult)

    def notes_bridge_factory(config: dict) -> GeminiLiveBridge:
        # Keeva as a meeting's note-taker (#57): the organisation's voice and live model, the meeting instruction (no
        # persona, AI notice or knowledge base) and its three tools. Turn ends are marked, for the audio gate
        # (telephony/meeting_notes.py), and an hour of notes outlives the six moves a call is allowed.
        return GeminiLiveBridge(
            connector_for(config), config.get("live_model") or cfg.gemini_live_model,
            build_system_instruction("", config.get("tenant_name") or "", config.get("department_extensions") or {},
                                     receptionist_name=config.get("receptionist_name"),
                                     staff=config.get("staff_directory") or [], meeting=True),
            build_meeting_tools(), voice=config.get("ai_voice") or "Aoede", mark_turns=True,
            max_resumes=NOTES_MAX_RESUMES,
        )

    def ami_client() -> AmiClient:
        return AmiClient(cfg.asterisk_ami_host, cfg.asterisk_ami_port, cfg.asterisk_ami_username,
                         cfg.asterisk_ami_secret)

    transferer = AsteriskTransferer(ami_client)
    rooms = AsteriskRooms(ami_client)  # meetings (#57): ConfBridge rooms over the same AMI user
    # One client per key and model pair, reused across calls.
    generators: dict[tuple[str, str, str | None], Generator] = {}

    def summary_generator(config: dict) -> Generator:
        models = (config.get("summary_model") or cfg.gemini_summary_model,
                  config.get("summary_fallback_model") if config.get("summary_model")
                  else cfg.gemini_summary_fallback_model or None)
        key = (api_key(config), *models)
        if key not in generators:
            generators[key] = gemini_generator(*key)
        return generators[key]

    async def summarizer(transcripts: list[dict], info: dict, config: dict | None = None):
        config = config or {}
        return await summarize_call(summary_generator(config), transcripts, info,
                                    departments=sorted(config.get("department_extensions") or {}),
                                    english=config.get("english_summaries", True) is not False)

    async def meeting_summarizer(transcript: list[tuple[str, str]], people: list[dict], config: dict | None = None):
        # A meeting with notes (#57): the same models and language setting as a call's summary.
        config = config or {}
        return await summarize_meeting(summary_generator(config), transcript, people,
                                       english=config.get("english_summaries", True) is not False)

    return TelephonyService(
        BackendClient(cfg.backend_url, cfg.internal_api_secret), bridge_factory, transferer, summarizer,
        dead_letter_dir=Path(cfg.log_dir) / "failed_ingest", notice_dir=Path(cfg.ai_notice_dir),
        waiting_dir=Path(cfg.waiting_audio_dir),
        consult_bridge_factory=consult_bridge_factory,
        rooms=rooms, meetings_dir=Path(cfg.log_dir) / "meetings", notes_bridge_factory=notes_bridge_factory,
        meeting_summarizer=meeting_summarizer,
    )


def configure_logging() -> None:
    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_dir / "telephony.log", maxBytes=10_000_000, backupCount=5, encoding="utf-8")
    console = logging.StreamHandler(sys.stderr)
    # Keys and passwords are taken out of every line; the level is LOG_LEVEL's (INFO when unset).
    log_safety.configure(settings, handlers=[file_handler, console])


async def main() -> None:
    configure_logging()
    service = build_service()
    servers = await service.start(settings.fastagi_host, settings.fastagi_port,
                                  settings.audiosocket_host, settings.audiosocket_port,
                                  control_port=settings.telephony_control_port,
                                  control_secret=settings.internal_api_secret)
    log.info("FastAGI on %s:%s, AudioSocket on %s:%s, backend %s, model %s",
             settings.fastagi_host, settings.fastagi_port, settings.audiosocket_host, settings.audiosocket_port,
             settings.backend_url, settings.gemini_live_model)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError, RuntimeError):  # Windows: Ctrl+C arrives as cancellation instead
            loop.add_signal_handler(sig, stop.set)
    try:
        await stop.wait()
    finally:
        log.info("Stopping: refusing new calls, finishing or handing off calls in progress")
        await service.shutdown(servers)


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(main())
