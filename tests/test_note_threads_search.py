"""הצורה של לב החיפוש בתגובות — ``note_threads.comment_search_pipeline`` — בלי מסד.

**מה כאן ומה לא.** ההתנהגות — מה נמצא, איזה קטע חוזר, ו"התגובה נמחקה" שאינה מפילה — נבדקת מול
מונגו אמיתי ב-``tests/test_notes_search_threads_mongo.py``: הצינור נשען על ``$let``, ``$filter``,
``$regexFind`` ו-``$group``, ומפרש שמחקה אותם היה בודק את המפרש. כאן נבדקים החוזים שאפשר לקרוא
מהצינור עצמו, ושכל אחד מהם כבר עלה בריפו הזה כתקלה: התחום של המשתמש, ההיטלה שקודמת לקיבוץ ובלי
מיון חוסם (שגיאה 292), יחידת החיתוך (H6), ושכללי ההתאמה הם של גוף הפתק.
"""

from __future__ import annotations

import json
import re

import pytest

import note_threads as nt
from sticky_notes_target import NOTE_SEARCH_PREVIEW_CHARS, note_search_filter


def _stages(pipeline):
    return [next(iter(stage)) for stage in pipeline]


def _ops(node, op):
    """כל הארגומנטים של האופרטור ``op`` בכל עומק של הצינור."""
    if isinstance(node, dict):
        return ([node[op]] if op in node else []) + [x for v in node.values() for x in _ops(v, op)]
    if isinstance(node, list):
        return [x for v in node for x in _ops(v, op)]
    return []


@pytest.mark.parametrize("needle", ["", None, 7, ["a"]])
def test_an_empty_or_non_string_needle_is_a_caller_error(needle):
    """מחט ריקה הייתה רג'קס שתופס כל תגובה — תשובה לשאלה שלא נשאלה. כמו בפילטר של הפתקים."""
    with pytest.raises(ValueError):
        nt.comment_search_pipeline(7, needle)


def test_a_needle_that_cannot_become_a_regex_never_reaches_the_database():
    """NUL — מונגו דוחה ``$regex`` שיש בו NUL בחריגה. ``note_search_needle_error`` היא הבדיקה המשותפת."""
    with pytest.raises(ValueError):
        nt.comment_search_pipeline(7, "a\x00b")


def test_the_search_is_scoped_to_the_user_first():
    """``user_id`` בשלב הראשון, כמספר — כל שאילתה על ``note_threads`` נושאת אותו, ותגובה בפתק של
    משתמש אחר אינה יכולה להיכנס. נופל אם הסינון יושמט מה-``$match``."""
    first = nt.comment_search_pipeline("7", "פתק")[0]["$match"]

    assert first["user_id"] == 7 and isinstance(first["user_id"], int)


def test_the_matching_rules_are_the_note_body_rules():
    """אותו דפוס ואותה אפשרות של ענף ה-``content`` בפילטר של הפתקים: ליטרלי, בלי רישיות. כלל שונה
    בגוף ובתגובות היה שני חיפושים שמתחזים לאחד. ``$regexMatch`` ו-``$regexFind`` מקבלים את אותו
    דפוס — אחרת הקטע היה יכול להיחתך סביב התאמה אחרת מזו שבחרה את התגובה."""
    needle = "a.b(c"
    pipeline = nt.comment_search_pipeline(7, needle)
    body_clause = note_search_filter(7, "x", search_content=True, content_needle=needle)["$or"][1]["content"]

    assert pipeline[0]["$match"]["comments.body"] == body_clause
    for op in ("$regexMatch", "$regexFind"):
        found = _ops(pipeline, op)
        assert found and {(f["regex"], f["options"]) for f in found} == {(re.escape(needle), "i")}, (op, found)


def test_the_bodies_drop_right_after_the_match_and_there_is_no_blocking_sort():
    """``amir-bug-patterns``, ``BY-STACK/mongodb.md`` דפוס 5 ושגיאה 292: ההיטלה צמודה ל-``$match``,
    והיא **הכללה** — ``comments`` אינו ממשיך, ולכן שום גוף של תגובה אינו נכנס לקיבוץ, ואינו מגיע
    לפייתון. ואין ``$sort`` בכלל: מיון לפני הקיבוץ היה מיון חוסם של כל השרשורים התואמים בהיסטוריה
    של המשתמש, בלי תקרה. נופל אם ההיטלה תזוז, תהפוך להחרגה, או אם יחזור שלב מיון."""
    pipeline = nt.comment_search_pipeline(7, "פתק")

    assert _stages(pipeline) == ["$match", "$project", "$match", "$group"]
    projected = pipeline[1]["$project"]
    assert set(projected) == {"_id", "note_id", "status", "hit"}
    assert all(value == 1 for key, value in projected.items() if key != "hit")


def test_inside_a_thread_the_newest_match_is_chosen_by_its_time_and_not_by_its_place():
    """לאוסף שני כותבים עם שעונים נפרדים, ולכן סדר ה-``$push`` יכול להיפרד מסדר ``created_at``. הבחירה
    בתוך שרשור היא לפי ``created_at`` (``$reduce``), ובשוויון — המאוחרת בסדר השרשור (``$gte``) — ולא
    ``$last`` של המערך. ההתנהגות עצמה נבדקת מול מונגו אמיתי; כאן — שאין ``$last`` על ההתאמות."""
    pipeline = nt.comment_search_pipeline(7, "פתק")

    assert _ops(pipeline, "$last") == []
    [reduce] = _ops(pipeline, "$reduce")
    assert reduce["input"] == "$$matches"
    assert {"$gte": ["$$this.created_at", "$$value.created_at"]} in _ops(reduce, "$or")[0]


def test_one_representative_per_note_chosen_by_a_total_order():
    """פתק אחד, נציג אחד, ב-``$top``: התגובה התואמת החדשה ביותר, ו-``_id`` של השרשור שובר שוויון —
    כך שהבחירה קבועה בין קריאות (``unsorted-representative``). נופל אם שובר השוויון יושמט."""
    group = nt.comment_search_pipeline(7, "פתק")[3]["$group"]

    assert group["_id"] == "$note_id"
    assert set(group) == {"_id", "top"}
    assert group["top"]["$top"]["sortBy"] == {"hit.comment_at": -1, "_id": -1}


def test_the_snippet_is_measured_and_cut_in_characters_not_bytes():
    """H6: ``idx`` של ``$regexFind`` הוא אינדקס **תווים**, ולכן גם החיתוך והמדידה בתווים.
    ``$substrBytes`` על אינדקס תווים נוחת באמצע אות עברית ומפיל את השאילתה (``Location28657``)."""
    text = json.dumps(nt.comment_search_pipeline(7, "פתק"))

    assert "Bytes" not in text
    assert '"$substrCP"' in text and '"$strLenCP"' in text


def test_the_snippet_is_as_long_as_the_body_preview():
    """הכרעת המשתמש: הקטע מהתגובה באורך התצוגה המקדימה של הגוף — **אותו קבוע**, לא מספר שמוקלד שוב."""
    assert nt.COMMENT_SNIPPET_CHARS == NOTE_SEARCH_PREVIEW_CHARS
    assert 0 < nt.COMMENT_SNIPPET_LEAD_CHARS < nt.COMMENT_SNIPPET_CHARS
    assert f'"$substrCP": ["$$body", "$$start", {nt.COMMENT_SNIPPET_CHARS}]' in json.dumps(
        nt.comment_search_pipeline(7, "פתק"))


def test_a_deleted_comment_is_read_as_an_empty_string_and_not_as_a_missing_field():
    """"התגובה נמחקה" נשארת במערך בלי ``body``, ו-``$regexMatch`` דורש מחרוזת. כל גוף שהצינור קורא
    עובר ``$type`` לפני כן — חסר, ``null`` או ערך שאינו מחרוזת נקראים כמחרוזת ריקה. ההתנהגות עצמה
    נבדקת מול מונגו אמיתי; כאן — שאין קריאה של ``body`` בלי ההגנה."""
    pipeline = nt.comment_search_pipeline(7, "פתק")

    reads = re.findall(r'"\$\$(?:c|chosen)\.body"', json.dumps(pipeline))
    guarded = [cond for cond in _ops(pipeline, "$cond")
               if isinstance(cond, list) and cond[0] == {"$eq": [{"$type": cond[1]}, "string"]}
               and cond[1] in ("$$c.body", "$$chosen.body") and cond[2] == ""]
    # כל גוף נקרא פעמיים בתוך ההגנה (ב-``$type`` ובענף ה"כן"), ואף פעם מחוצה לה.
    assert guarded and len(reads) == 2 * len(guarded), (reads, guarded)


def test_search_comments_keeps_only_canonical_note_ids_and_known_statuses():
    """הקורא מעביר את המפתחות לפילטר של הפתקים, שממיר אותם ל-``ObjectId`` — ולכן מזהה שלא נכתב כאן
    (לא בצורה הקנונית) מדולג, וסטטוס שאינו מוכר חוזר כ-``None`` ולא כניחוש של "פתוח"."""
    good = "6a8cfe7e35f97a799c443650"

    class _Threads:
        # השורות בצורה של ה-``$group``: ``top`` הוא ה-``output`` של ``$top`` — מערך, בסדר של הצינור.
        def aggregate(self, pipeline):
            return iter([
                {"_id": good, "top": ["t1", "weird", "קטע", True, 1]},
                {"_id": good.upper().replace("A", "a", 1), "top": ["t2", "open", "x", False, False]},
                {"_id": "not-an-id", "top": ["t3", "open", "x", False, False]},
                {"_id": "6a8cfe7e35f97a799c443651", "top": ["t4", "open", "x"]},  # צורה אחרת — מדולגת
            ])

    found = nt.search_comments(_Threads(), user_id=7, needle="קטע")

    assert found == {good: {"thread_id": "t1", "status": None, "snippet": "קטע",
                            "snippet_cut_start": True, "snippet_cut_end": False}}
