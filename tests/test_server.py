from telephony.gemini_audio_bridge import GeminiLiveBridge
from telephony.rooms import AsteriskRooms
from telephony.server import build_service
from telephony.service import TelephonyService
from telephony.warm_transfer import AsteriskTransferer

CONFIG = {"tenant_id": 1, "tenant_name": "Acme", "ai_persona_prompt": "Be kind.",
          "ai_fallback_extension": "100", "press_zero_enabled": True, "department_extensions": {"billing": "1001"}}


def test_build_service_wires_real_components():
    service = build_service()
    assert isinstance(service, TelephonyService)
    assert isinstance(service.transferer, AsteriskTransferer)
    assert service.dead_letter_dir.name == "failed_ingest"
    # Meetings (#57): ConfBridge rooms over the same AMI as transfers, the service's consults for the legs.
    assert isinstance(service.meetings.rooms, AsteriskRooms) and service.meetings.consults is service
    assert service.meetings.rooms._ami is service.transferer._ami


def test_undelivered_call_records_go_to_the_log_folder(tmp_path):
    from backend.config import settings

    service = build_service(settings.model_copy(update={"log_dir": str(tmp_path)}))
    assert service.dead_letter_dir == tmp_path / "failed_ingest"
    # A meeting's state, and a meeting record the backend didn't take, are kept beside them.
    assert service.meetings.store_dir == tmp_path / "meetings"
    assert service.meetings.dead_letter_dir == tmp_path / "failed_ingest"


def test_the_telephony_log_is_written_to_the_log_folder(tmp_path, monkeypatch):
    import logging

    from backend.config import settings
    from telephony import server

    monkeypatch.setattr(settings, "log_dir", str(tmp_path / "logs"))
    root = logging.getLogger()
    before = list(root.handlers)
    monkeypatch.setattr(root, "handlers", [])  # basicConfig only configures a root logger without handlers
    try:
        server.configure_logging()
        files = [h for h in root.handlers if isinstance(h, logging.FileHandler)]
        assert [h.baseFilename for h in files] == [str(tmp_path / "logs" / "telephony.log")]
    finally:
        for handler in root.handlers:
            handler.close()
        root.handlers = before


def test_bridge_factory_tells_the_ai_the_callers_number():
    bridge = build_service().bridge_factory({**CONFIG, "caller_number": "+971501234567"})
    assert "+971501234567" in bridge.system_instruction


def test_the_ai_offers_press_0_only_when_the_organisation_has_a_fallback_extension():
    assert "press 0" in build_service().bridge_factory(CONFIG).system_instruction
    assert "press 0" not in build_service().bridge_factory({**CONFIG, "ai_fallback_extension": None}).system_instruction
    assert "press 0" not in build_service().bridge_factory({**CONFIG, "press_zero_enabled": False}).system_instruction


def test_bridge_factory_builds_tenant_specific_session():
    bridge = build_service().bridge_factory(CONFIG)
    assert isinstance(bridge, GeminiLiveBridge)
    assert "Acme" in bridge.system_instruction and "billing" in bridge.system_instruction
    names = {d["name"] for d in bridge.tools[0]["function_declarations"]}
    assert "request_warm_transfer" in names


async def test_the_service_starts_without_a_gemini_key_and_calls_fall_back(monkeypatch):
    """A packaged install may be set up without a key. The telephony service must still start (on Linux it starts
    with the dashboard); a call then can't open its Gemini session, and the session hands the caller to a person."""
    import pytest

    from backend.config import settings

    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):  # the SDK would fall back to these
        monkeypatch.delenv(name, raising=False)
    service = build_service(settings.model_copy(update={"gemini_api_key": ""}))
    bridge = service.bridge_factory(CONFIG)
    with pytest.raises(RuntimeError, match="No Gemini API key"):
        await bridge.connect()


async def test_the_colleagues_leg_connects_with_the_key_from_the_dashboard(monkeypatch):
    """With .env's key empty, a warm transfer's colleague leg uses the key that came with the call."""
    from backend.config import settings
    from telephony import server
    from telephony.consult import ConsultContext

    keys = []
    monkeypatch.setattr(server, "gemini_connector", lambda key: keys.append(key) or (lambda model, config: None))
    service = build_service(settings.model_copy(update={"gemini_api_key": ""}))
    consult = ConsultContext("c1", "call-1", {"department": "billing"}, ask_notes=False,
                             settings={"tenant_name": "Acme", "gemini_api_key": "dashboard-key-0123456789"})
    service.consult_bridge_factory(consult)
    assert keys == ["dashboard-key-0123456789"]


def test_nobody_is_offered_by_name_after_hours():
    from telephony.hours import DAYS

    staff = [{"name": "John Smith", "extension": "1023", "department": None}]
    config = {**CONFIG, "staff_directory": staff, "time_zone": "UTC", "opening_hours": {d: [] for d in DAYS}}
    bridge = build_service().bridge_factory(config)
    assert all(d["name"] != "transfer_to_person" for d in bridge.tools[0]["function_declarations"])
    assert "John Smith" not in bridge.system_instruction
    open_bridge = build_service().bridge_factory({**CONFIG, "staff_directory": staff})
    assert "John Smith" in open_bridge.system_instruction


def test_keeva_can_note_a_department_when_the_office_is_closed():
    from telephony.hours import DAYS

    closed = build_service().bridge_factory({**CONFIG, "time_zone": "UTC", "opening_hours": {d: [] for d in DAYS}})
    decls = {d["name"]: d for d in closed.tools[0]["function_declarations"]}
    assert "request_warm_transfer" not in decls
    assert decls["leave_voicemail_note"]["parameters"]["properties"]["department"]["enum"] == ["billing"]
    assert "include it as `department`" in closed.system_instruction


async def test_the_summary_is_offered_the_organisations_departments(monkeypatch):
    from telephony import server

    prompts = []

    async def generate(prompt):
        prompts.append(prompt)
        return '{"summary": "Invoice query.", "action_items": [], "department": "billing"}'

    monkeypatch.setattr(server, "gemini_generator", lambda *key: generate)
    notes = await build_service().summarizer([{"speaker": "caller", "text": "My invoice", "timestamp_ms": 0}],
                                             {}, CONFIG)
    assert notes.department == "billing" and "departments the call was about: billing" in prompts[0]
