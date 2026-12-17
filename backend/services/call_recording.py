"""Call recording (#32): the rules for switching it on.

Recording needs the AI notice to tell callers the call is recorded (the default wording says only "transcribed", so
the organisation rewords it first), and this server needs ffmpeg to turn the call's audio into a file.
"""
from backend.services import ai_notice

NEEDS_NOTICE = "Add that the call is recorded to the AI notice first."
KEEP_NOTICE = ("Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: "
               "callers must be told while recording is on.")
NEEDS_FFMPEG = "This server can't record calls yet: install ffmpeg."


def problem(tenant, ffmpeg_present: bool) -> str | None:
    """Why `tenant` can't switch call recording on, in plain words; None when it can. The notice is judged as the
    callers hear it: the organisation's own wording, or the default when it has none, and the notice must be on."""
    if not tenant.ai_notice_enabled or not ai_notice.says_recorded(ai_notice.render(tenant)):
        return NEEDS_NOTICE
    if not ffmpeg_present:
        return NEEDS_FFMPEG
    return None
