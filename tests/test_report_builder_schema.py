import re

import pytest
from pydantic import ValidationError

from backend.models import CallLog
from backend.models.types import EncryptedJSON, EncryptedText
from backend.permissions import Cap
from backend.schemas.report_builder import CustomDefinition, has_control_characters
from backend.schemas.reports import ExportRequest, ReportFilters, ReportRequest, ReportResult
from backend.services.reports.fields import FIELDS, MAX_COLUMNS

# the whole message from the plan's copy table, not a prefix
HOURS_TOO_LONG_TEXT = re.escape("Group by hour works for up to 31 days. Choose fewer days or group by day.")


def cols(*keys):
    return [{"field": k} for k in keys]


def defn(**kw):
    return CustomDefinition.model_validate({"columns": cols("started_at", "duration_seconds"), **kw})


def test_every_encrypted_column_is_flagged():
    for f in FIELDS.values():
        kind = type(CallLog.__table__.c[f.source].type)
        assert (kind in (EncryptedText, EncryptedJSON)) == f.encrypted, f.key
        if f.encrypted:
            assert f.cap == Cap.CALLS_VIEW and not f.sortable and f.aggregate is None


def test_transcripts_are_not_in_the_catalogue():
    assert not {"transcript", "transcripts", "voicemail_message", "security_flags",
                "attention_reason"} & {f.source for f in FIELDS.values()}
    assert len(FIELDS) == 22


def test_names_that_may_hold_a_number_are_masked():
    # P4's shown_name rule: a carrier's caller ID name can be a number
    for key in ("caller_name", "caller_company"):
        assert FIELDS[key].display == "name" and FIELDS[key].maskable, key
    assert {k for k, f in FIELDS.items() if f.maskable} == {"caller_id", "callback_number", "caller_name",
                                                           "caller_company"}


def test_spam_reads_the_spam_reason():
    assert str(FIELDS["spam"].expression()) == str(CallLog.spam_reason.is_not(None))
    assert FIELDS["started_at"].expression() is CallLog.started_at


def test_unknown_field_is_refused():
    with pytest.raises(ValidationError, match="There's no column called that."):
        CustomDefinition.model_validate({"columns": cols("started_at", "ai_summary) --")})
    with pytest.raises(ValidationError):
        CustomDefinition.model_validate({"columns": cols("started_at"), "group_by": "caller_id"})


def test_too_many_columns_are_refused():
    keys = list(FIELDS)
    with pytest.raises(ValidationError):
        CustomDefinition.model_validate({"columns": []})
    with pytest.raises(ValidationError, match="Each column can be added once."):
        CustomDefinition.model_validate({"columns": cols("started_at", "started_at")})
    many = [{"field": keys[i % len(keys)], "label": f"c{i}"} for i in range(MAX_COLUMNS + 1)]
    with pytest.raises(ValidationError) as caught:
        CustomDefinition.model_validate({"columns": many})
    assert [e["type"] for e in caught.value.errors()] == ["too_long"]  # the length rule, not the "once" rule


def test_labels_are_short_plain_text():
    ok = CustomDefinition.model_validate({"columns": [{"field": "caller_name", "label": "  Who  "},
                                                      {"field": "started_at", "label": ""}]})
    assert [c.label for c in ok.columns] == ["Who", None]
    assert CustomDefinition.model_validate({"columns": [{"field": "caller_name", "label": "a" * 60}]})
    for bad in ("a" * 61, "Line\nbreak", "tab\tbed", "zero" + chr(0x200B) + "width",
                "line" + chr(0x2028) + "sep", "para" + chr(0x2029) + "sep"):
        with pytest.raises(ValidationError):
            CustomDefinition.model_validate({"columns": [{"field": "caller_name", "label": bad}]})


def test_one_control_character_rule():
    assert has_control_characters("a" + chr(0x200B) + "b") and has_control_characters("a" + chr(0x2028) + "b")
    assert not has_control_characters("Who called – عربي")


def test_builder_rejects_free_text_formats():
    for field, value in (("date_format", "{0.__class__}"), ("date_format", '%Y;@"'), ("duration_format", "[h]"),
                         ("orientation", "sideways"), ("paper", "A4"), ("layout", "cards"), ("chart", "pie")):
        with pytest.raises(ValidationError):
            defn(**{field: value})


def test_layouts_need_what_they_draw():
    with pytest.raises(ValidationError, match="Choose what to group by for a summary or a chart."):
        defn(layout="summary")
    with pytest.raises(ValidationError, match="Choose what to group by for a summary or a chart."):
        defn(layout="chart_and_table")
    with pytest.raises(ValidationError, match="A line chart needs grouping by hour, day, week or month."):
        defn(layout="chart_and_table", group_by="department", chart="line")
    assert defn(layout="chart_and_table", group_by="day", chart="line").chart == "line"


def test_sort_is_one_of_the_columns_and_sortable():
    with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
        defn(sort="caller_name")  # not chosen
    with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
        CustomDefinition.model_validate({"columns": cols("started_at", "ai_summary"), "sort": "ai_summary"})
    with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
        ReportRequest(filters=ReportFilters(), sort="caller_name", definition=defn())  # a header click, too
    with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
        ExportRequest(filters=ReportFilters(), format="csv", sort="caller_name", definition=defn())
    assert ReportRequest(sort="duration_seconds", definition=defn()).sort == "duration_seconds"


def test_a_masked_sort_is_not_a_validation_error():
    # Project 0: not a 422. build_custom falls back to newest first (Task 3: test_masked_sort_falls_back_to_newest_first)
    d = CustomDefinition.model_validate({"columns": cols("caller_id", "started_at"), "sort": "caller_id"})
    assert ReportRequest(filters=ReportFilters(mask_numbers=True), definition=d).definition.sort == "caller_id"
    ExportRequest(filters=ReportFilters(mask_numbers=True), format="csv", sort="caller_id", definition=d)


def test_hour_groups_are_limited_to_31_days():
    d = defn(group_by="hour")
    month = {"range": "custom", "date_from": "2026-10-01", "date_to": "2026-10-31"}
    ReportRequest(filters=ReportFilters(**month), definition=d)  # 31 days: fine
    with pytest.raises(ValidationError, match=HOURS_TOO_LONG_TEXT):
        ReportRequest(filters=ReportFilters(**{**month, "date_to": "2026-11-01"}), definition=d)
    with pytest.raises(ValidationError, match=HOURS_TOO_LONG_TEXT):
        ExportRequest(filters=ReportFilters(**{**month, "date_to": "2026-11-01"}), format="pdf", definition=d)
    ReportRequest(filters=ReportFilters(**{**month, "date_to": "2026-11-01"}), definition=defn(group_by="day"))


def test_definition_cannot_carry_filters_or_tenant():
    for extra in ({"tenant_id": 2}, {"filters": {}}, {"caller_number": "+971501234567"}, {"sql": "1"}):
        with pytest.raises(ValidationError):
            CustomDefinition.model_validate({"columns": cols("started_at"), **extra})


def test_has_encrypted():
    assert not defn().has_encrypted()
    assert CustomDefinition.model_validate({"columns": cols("started_at", "action_items")}).has_encrypted()


def test_phase_one_requests_and_results_are_unchanged():
    assert ReportRequest().definition is None and ExportRequest(filters=ReportFilters(), format="csv").definition is None
    result = ReportResult(key="k", title="t", subtitle="", organisation="o", generated_by="g",
                          generated_at="2026-11-27T00:00:00", time_zone="UTC", period_label="p", chips=[])
    dumped = result.model_dump()
    assert dumped["line"] is None and dumped["formats"] is None and dumped["download_limit"] is None
    assert dumped["page"] == {"orientation": "landscape", "paper": "a4"}
