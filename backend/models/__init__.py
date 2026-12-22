from backend.models.audit import AuditEvent
from backend.models.backup_record import BackupRecord
from backend.models.calendar import Appointment, BookingSettings, CalendarConnection, CalendarOAuthState
from backend.models.call_log import CallLog, Disposition, Speaker, Transcript
from backend.models.call_tally import CallTally
from backend.models.call_tally_breakdown import CallTallyBreakdown
from backend.models.contact import Contact
from backend.models.incident import Incident
from backend.models.integration import ApiToken, Webhook, WebhookDelivery
from backend.models.knowledge import KnowledgeChunk, KnowledgePage, KnowledgeQuestion, KnowledgeSource
from backend.models.membership import MemberRole, Membership
from backend.models.role import Role
from backend.models.session import UserSession
from backend.models.staff_pin import StaffPin
from backend.models.system_setting import SystemSetting
from backend.models.tenant import Tenant
from backend.models.test_call import TestCall
from backend.models.two_step import LoginChallenge, RecoveryCode, UserFactor
from backend.models.user import User, UserRole
from backend.models.verification_code import VerificationCode
from backend.models.waiting_audio import WaitingAudioFile

__all__ = ["ApiToken", "Appointment", "AuditEvent", "BackupRecord", "BookingSettings", "CalendarConnection", "CalendarOAuthState", "CallLog", "CallTally", "CallTallyBreakdown", "Contact", "Disposition", "Incident", "KnowledgeChunk", "KnowledgePage", "KnowledgeQuestion", "KnowledgeSource", "LoginChallenge", "MemberRole", "Membership", "RecoveryCode", "Role", "Speaker", "StaffPin", "SystemSetting",
           "Tenant", "TestCall", "Transcript", "User", "UserFactor", "UserRole", "UserSession", "VerificationCode",
           "WaitingAudioFile", "Webhook", "WebhookDelivery"]

from backend.models.call_block import CallBlockEntry  # noqa: E402 - spam and robocall blocking (issue #35)

__all__ += ["CallBlockEntry"]

from backend.models.caller_privacy import CallerOptOut  # noqa: E402 - caller data requests (issue #37)

__all__ += ["CallerOptOut"]

from backend.models.report_template import ReportTemplate, ReportTemplateShare  # noqa: E402 - saved reports

__all__ += ["ReportTemplate", "ReportTemplateShare"]

from backend.models.report_export import ReportExport  # noqa: E402 - background report downloads (#49)

__all__ += ["ReportExport"]

from backend.models.report_schedule import (  # noqa: E402 - scheduled report emails
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
)

__all__ += ["ReportSchedule", "ReportScheduleRecipient", "ReportScheduleRun"]

from backend.models.return_call import OutboundCall, ReturnCallLink  # noqa: E402 - return calls (#58)

__all__ += ["OutboundCall", "ReturnCallLink"]

from backend.models.brand_logo import BrandLogo  # noqa: E402 - branding per organisation (#22)

__all__ += ["BrandLogo"]

from backend.models.brand_font import BrandFont  # noqa: E402 - uploaded fonts (#22, themes)

__all__ += ["BrandFont"]

from backend.models.name_sound import NameSound  # noqa: E402 - how a name is said (#68)

__all__ += ["NameSound"]
