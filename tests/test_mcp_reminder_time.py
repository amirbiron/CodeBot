"""הזמן של ``codekeeper_set_note_reminder`` — ``mcp_server/reminder_time.py``, בלי מסד ובלי פרוטוקול.

פונקציה טהורה, ולכן הקריאה הישירה היא הממשק (``testing.md`` §1). מה שהפרוטוקול עושה לערכים לפני שהם
מגיעים לכאן (``StrictInt``, ``pre_parse_json``) נבדק דרך ``call_tool`` ב-``tests/test_note_reminders_mcp.py``.

``now`` מוזרק, ולכן אין כאן שעון: כל מועד מחושב מול רגע קבוע. המעברים של ``Asia/Jerusalem`` ב-2027
נמדדו מ-``tzdata`` (סריקה שעתית של השנה): 2027-03-26 בשעה 00:00 UTC (02:00 ← 03:00 מקומי), ו-2027-10-30
בשעה 23:00 UTC (02:00 ← 01:00 מקומי).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from mcp_server import reminder_time as rt

NOW = datetime(2026, 12, 4, 10, 0, 0, 123456, tzinfo=timezone.utc)
JLM = "Asia/Jerusalem"


def _resolve(**kwargs):
    args = {"in_minutes": None, "local_time": None, "time_zone": None, "now": NOW}
    args.update(kwargs)
    return rt.resolve_reminder_time(**args)


def _error(result) -> str:
    assert isinstance(result, dict) and result.get("ok") is False, result
    return result["error"]


# -- שתי הדרכים -----------------------------------------------------------------------------


def test_minutes_from_now_count_from_the_given_moment():
    when = _resolve(in_minutes=90)
    assert when.remind_at == NOW + timedelta(minutes=90)
    assert when.zone is None


def test_a_local_time_with_its_zone_is_converted_to_utc():
    when = _resolve(local_time="2026-12-04T14:30", time_zone=JLM)
    assert when.remind_at == datetime(2026, 12, 4, 12, 30, tzinfo=timezone.utc)  # חורף: +02:00
    assert rt.local_echo(when.remind_at, when.zone) == "2026-12-04T14:30+02:00"


def test_a_zone_beside_minutes_only_adds_the_local_echo():
    """אזור זמן לצד דקות מעכשיו אינו משנה את המועד — רק מוסיף שעה מקומית להד."""
    plain = _resolve(in_minutes=30)
    zoned = _resolve(in_minutes=30, time_zone="America/New_York")
    assert zoned.remind_at == plain.remind_at
    assert rt.local_echo(zoned.remind_at, zoned.zone) == "2026-12-04T05:30-05:00"


# -- מעבר שעון, לשני הכיוונים ----------------------------------------------------------------


def test_a_local_time_in_the_spring_gap_comes_back_shifted_in_the_echo():
    """02:30 אינו קיים ב-26.03.2027 בירושלים. ``fold=0`` קורא אותו לפי ה-offset שלפני המעבר — 00:30
    UTC — וההד, שמחושב מהמועד, מראה 03:30: הסטייה גלויה ולא נבלעת."""
    when = _resolve(local_time="2027-03-26T02:30", time_zone=JLM)
    assert when.remind_at == datetime(2027, 3, 26, 0, 30, tzinfo=timezone.utc)
    assert rt.local_echo(when.remind_at, when.zone) == "2027-03-26T03:30+03:00"


def test_a_local_time_in_the_autumn_overlap_is_the_first_one_and_says_so():
    """01:30 קיים פעמיים ב-31.10.2027. ``fold=0`` בוחר את הראשון (שעון קיץ, ‎+03:00), וה-offset בהד
    אומר איזה מהשניים נקבע."""
    when = _resolve(local_time="2027-10-31T01:30", time_zone=JLM)
    assert when.remind_at == datetime(2027, 10, 30, 22, 30, tzinfo=timezone.utc)
    assert rt.local_echo(when.remind_at, when.zone) == "2027-10-31T01:30+03:00"


# -- צורת הבקשה ----------------------------------------------------------------------------


def test_both_ways_together_are_refused_not_decided():
    assert _error(_resolve(in_minutes=10, local_time="2026-12-04T14:30", time_zone=JLM)) == (
        "in_minutes_and_local_time"
    )


def test_neither_way_is_refused():
    assert _error(_resolve()) == "time_required"
    assert _error(_resolve(time_zone=JLM)) == "time_required"


def test_a_local_time_without_a_zone_is_refused_and_there_is_no_default():
    """ההחלטה: אין ברירת מחדל לאזור הזמן. ``Asia/Jerusalem`` שקט — מה שהוובאפ עושה כשהדפדפן לא שלח
    ``tz`` — היה תזכורת בשעה שגויה למשתמש מחוץ לאזור."""
    result = _resolve(local_time="2026-12-04T14:30")
    assert _error(result) == "local_time_needs_time_zone"
    assert "in_minutes" in result["hint"]


# -- הצורה של local_time ---------------------------------------------------------------------


@pytest.mark.parametrize("value", [
    "2026-12-04T14:30Z",
    "2026-12-04T14:30z",
    "2026-12-04T14:30+02:00",
    "2026-12-04T14:30-0500",
    "2026-12-04T14:30:00+02:00",
    "2026-12-04T14:30:00.000Z",
])
def test_an_offset_or_z_is_refused_with_a_pointer_to_time_zone(value):
    """``_parse_when_to_utc`` של הוובאפ חותך ל-16 תווים, ולכן offset או ``Z`` נזרקים שם בשקט והשעה
    נקראת כמקומית. כאן — סירוב, עם הפניה לפרמטר של אזור הזמן."""
    result = _resolve(local_time=value, time_zone=JLM)
    assert _error(result) == "local_time_has_offset"
    assert "time_zone" in result["hint"]


@pytest.mark.parametrize("value", [
    "2026-12-04 14:30",          # רווח במקום T
    "2026-12-04T14:30:00",       # שניות
    "2026-12-04T1430",
    "04/12/2026 14:30",
    "tomorrow at 9",             # טקסט חופשי — הוובאפ מקבל, כאן לא
    "٢٠٢٦-١٢-٠٤T14:30",          # ספרות של כתב אחר: ``\\d`` היה תופס אותן
    "2026-13-04T14:30",          # צורה נכונה, תאריך שאינו קיים
    "2027-02-29T09:00",
    "2026-12-04T24:00",
    "",
    123,
    ["2026-12-04T14:30"],
])
def test_anything_but_the_exact_form_is_refused(value):
    result = _resolve(local_time=value, time_zone=JLM)
    assert _error(result) == "invalid_local_time"
    assert result["expected"] == rt.LOCAL_TIME_FORMAT


# -- אזור הזמן -------------------------------------------------------------------------------


@pytest.mark.parametrize("zone", ["Mars/Olympus", "asia/jerusalem", "", "../etc/passwd", "/etc/localtime",
                                  "Asia/Jerusalem\x00", "A" * 5000, 7])
def test_an_unknown_zone_is_refused_not_replaced_by_utc(zone):
    """על אזור שלא נמצא ``_parse_when_to_utc`` נופל בשקט ל-UTC. כאן — סירוב, גם לצורות ש-``ZoneInfo``
    עצמו היה זורק עליהן ``ValueError`` או ``OSError``: השם נבדק מול רשימת היתר לפני ``ZoneInfo``."""
    assert _error(_resolve(local_time="2026-12-04T14:30", time_zone=zone)) == "unknown_time_zone"


@pytest.mark.parametrize("zone", ["localtime", "Factory"])
def test_the_servers_own_zone_is_not_a_user_zone(zone):
    """``localtime`` הוא אזור הזמן של השרת, ו-``Factory`` הוא "-00" — ברירת המחדל השקטה בשם אחר."""
    assert _error(_resolve(local_time="2026-12-04T14:30", time_zone=zone)) == "unknown_time_zone"


def test_an_unknown_zone_beside_minutes_is_refused_too():
    assert _error(_resolve(in_minutes=10, time_zone="Mars/Olympus")) == "unknown_time_zone"


def test_without_a_time_zone_database_the_answer_says_so_and_points_to_minutes(monkeypatch):
    """בלי ספריית אזורי זמן כל שם היה ``unknown_time_zone``, והסוכן היה מחפש טעות שאינה שלו."""
    monkeypatch.setattr(rt.zoneinfo, "available_timezones", lambda: set())
    rt._user_time_zones.cache_clear()
    try:
        result = _resolve(local_time="2026-12-04T14:30", time_zone=JLM)
    finally:
        rt._user_time_zones.cache_clear()
    assert _error(result) == "time_zones_unavailable"
    assert "in_minutes" in result["hint"]


# -- המועד עצמו ------------------------------------------------------------------------------


def test_a_past_local_time_is_refused_with_the_servers_time():
    """סוכן בלי שעון יכול לתקן מהשעה של השרת — UTC, והמקומית באזור שמסר."""
    result = _resolve(local_time="2026-12-04T11:59", time_zone=JLM)  # 09:59 UTC, דקה לפני NOW
    assert _error(result) == "time_in_past"
    assert result["now"] == {"utc": "2026-12-04T10:00:00+00:00", "local_time": "2026-12-04T12:00+02:00"}


def test_the_present_minute_itself_is_already_past():
    """``<=`` כמו בוובאפ: מועד ששווה לעכשיו אינו עתידי."""
    exact = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    assert _error(rt.resolve_reminder_time(
        in_minutes=None, local_time="2026-12-04T12:00", time_zone=JLM, now=exact)) == "time_in_past"


def test_beyond_the_ceiling_is_refused_and_up_to_it_is_set():
    edge = NOW.astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=rt.REMINDER_MAX_DAYS)
    inside = edge.strftime("%Y-%m-%dT%H:%M")
    assert _resolve(local_time=inside, time_zone="UTC").remind_at == edge
    beyond = (edge + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M")
    result = _resolve(local_time=beyond, time_zone="UTC")
    assert _error(result) == "time_too_far"
    assert result["max_days"] == rt.REMINDER_MAX_DAYS


def test_the_same_date_next_year_is_inside_the_ceiling_across_a_leap_day():
    """"עד שנה", ו-366 ולא 365: 1 במרץ 2027 ← 1 במרץ 2028 חוצה את 29 בפברואר 2028."""
    march = datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)
    when = rt.resolve_reminder_time(in_minutes=None, local_time="2028-03-01T08:59", time_zone="UTC", now=march)
    assert isinstance(when, rt.ReminderTime)


@pytest.mark.parametrize("value, error", [
    ("0001-01-01T00:30", "time_in_past"),   # ההמרה ל-UTC יוצאת מטווח datetime
    ("9999-12-31T23:59", "time_too_far"),
])
def test_dates_whose_conversion_leaves_the_datetime_range_are_refused_by_side(value, error):
    zone = JLM if value.startswith("0001") else "America/New_York"
    assert _error(_resolve(local_time=value, time_zone=zone)) == error


# -- דקות מעכשיו -----------------------------------------------------------------------------


@pytest.mark.parametrize("value", [True, False, 0, -1, rt.MAX_IN_MINUTES + 1, 1.5, 30.0, "30"])
def test_minutes_that_are_not_a_whole_number_in_range_are_refused(value):
    """``bool`` הוא ``int`` בפייתון, ולכן ``True`` היה דקה אחת בשקט. זו הרשת למי שקורא ל-handler ישירות;
    דרך הפרוטוקול ``True`` ו-``"30"`` נדחים כבר ב-``StrictInt`` של הסכמה (``tests/test_note_reminders_mcp.py``)."""
    result = _resolve(in_minutes=value)
    assert _error(result) == "invalid_in_minutes"
    assert (result["min"], result["max"]) == (rt.MIN_IN_MINUTES, rt.MAX_IN_MINUTES)


def test_the_minute_bounds_are_inclusive_and_match_the_day_ceiling():
    assert _resolve(in_minutes=rt.MIN_IN_MINUTES).remind_at == NOW + timedelta(minutes=1)
    assert _resolve(in_minutes=rt.MAX_IN_MINUTES).remind_at == NOW + timedelta(days=rt.REMINDER_MAX_DAYS)


def test_the_echo_of_a_naive_value_reads_it_as_utc():
    """ערך נאיבי מהמסד הוא UTC (``file_dates.as_utc``), ולא שעון מקומי של השרת."""
    from zoneinfo import ZoneInfo

    assert rt.local_echo(datetime(2026, 12, 4, 12, 30), ZoneInfo(JLM)) == "2026-12-04T14:30+02:00"
    assert rt.local_echo(datetime(2026, 12, 4, 12, 30), None) is None
    assert rt.local_echo("2026-12-04T12:30", ZoneInfo(JLM)) is None
