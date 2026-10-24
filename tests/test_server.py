from telephony.gemini_audio_bridge import GeminiLiveBridge
from telephony.server import build_service
from telephony.service import TelephonyService
from telephony.warm_transfer import AsteriskTransferer

CONFIG = {"tenant_id": 1, "tenant_name": "Acme", "ai_persona_prompt": "Be kind.",
          "ai_fallback_extension": "100", "department_extensions": {"billing": "1001"}}


def test_build_service_wires_real_components():
    service = build_service()
    assert isinstance(service, TelephonyService)
    assert isinstance(service.transferer, AsteriskTransferer)
    assert service.dead_letter_dir.name == "failed_ingest"


def test_bridge_factory_tells_the_ai_the_callers_number():
    bridge = build_service().bridge_factory({**CONFIG, "caller_number": "+971501234567"})
    assert "+971501234567" in bridge.system_instruction


def test_the_ai_offers_press_0_only_when_the_organisation_has_a_fallback_extension():
    assert "press 0" in build_service().bridge_factory(CONFIG).system_instruction
    assert "press 0" not in build_service().bridge_factory({**CONFIG, "ai_fallback_extension": None}).system_instruction


def test_bridge_factory_builds_tenant_specific_session():
    bridge = build_service().bridge_factory(CONFIG)
    assert isinstance(bridge, GeminiLiveBridge)
    assert "Acme" in bridge.system_instruction and "billing" in bridge.system_instruction
    names = {d["name"] for d in bridge.tools[0]["function_declarations"]}
    assert "request_warm_transfer" in names
