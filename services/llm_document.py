"""טקסט Markdown שלם שהולך למודל שפה וחוזר ממנו — מה שמשותף ל"סכם את המסמך" (``services/file_summary_service.py``)
ול"תעשה סדר" בעורך הציבורי (``services/editor_tidy_service.py``).

- **בדרך למודל:** :func:`boundary_id` — המזהה שבתגיות שתוחמות את הטקסט, כדי שהטקסט לא יוכל לסגור אותן בעצמו.
- **בחזרה:** :func:`unwrapped` — מודלים עוטפים לפעמים את כל התשובה בבלוק קוד, גם כשההנחיה אומרת לא. ו-
  :func:`opens_with_fence` — האם טקסט נפתח בעצמו בבלוק קוד, למי שהבלוק שלו הוא תוכן ולא עטיפה.

עד 25.12.2026 שלושתן ישבו בתוך "סכם". המודול טהור: בלי רשת, בלי מסד ובלי הגדרות.
"""

from __future__ import annotations

import hashlib
import re

#: אורך המזהה שבתגיות (:func:`boundary_id`), בתווים של הקס — 64 ביט מתוך SHA-256 של הטקסט.
BOUNDARY_ID_HEX_CHARS = 16


def boundary_id(text: str) -> str:
    """המזהה שבתגיות שתוחמות את ``text`` בהודעה למודל: רצף שאינו מופיע ב-``text``, גם לא באותיות גדולות. כך הטקסט לא יכול
    לכתוב בעצמו את תגית הסגירה שלו או תגית של הנחיות — מה שתגיות קבועות אפשרו: מסמך עם ``</document>`` ואחריו
    ``<instructions>`` נראה בדיוק כמו הנחיות של המשתמש, לפי ההנחיה למודל. זה הכלל של הגבול בין חלקים ב-MIME (RFC 2046,
    סעיף 5.1.1): הגבול לא מופיע בתוך אף חלק.

    **נגזר מהטקסט, ולא אקראי:** אותו טקסט מקבל אותו מזהה, ולכן ההודעה מתחילה באותו טקסט בכל בקשה עליו — התחילית שהמטמון
    האוטומטי של Gemini צריך (``build_messages`` של "סכם"). **הלולאה, ולא ההסתברות, מבטיחה שהמזהה לא בטקסט:** כשהוא כבר
    מופיע בו, נגזר המזהה הבא, מה-hash של הקודם."""
    folded = text.lower()
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
    while digest[:BOUNDARY_ID_HEX_CHARS] in folded:
        digest = hashlib.sha256(digest.encode("ascii")).hexdigest()
    return digest[:BOUNDARY_ID_HEX_CHARS]


#: תשובה שכולה בלוק קוד אחד של Markdown — גדר פותחת של שלושה ``` או ~ לפחות, עם שפה ``markdown`` / ``md`` או בלי שפה,
#: וגדר סוגרת בשורה האחרונה; בלוק ריק, בלי שורת גוף, הוא גם כזה. בלי ההסרה, הטקסט כולו היה מוצג כקוד. שתי הגדרות נתפסות
#: כאן כל אחת לחוד, וההתאמה ביניהן נבדקת ב-:func:`unwrapped`.
_WRAPPING_FENCE_RE = re.compile(
    r"\A(?P<indent> {0,3})(?P<fence>`{3,}|~{3,})[ \t]*(?:markdown|md)?[ \t]*\n(?:(?P<body>.*?)\n)? {0,3}(?P<close>`{3,}|~{3,})[ \t]*\Z",
    re.DOTALL | re.IGNORECASE)

#: גדר פותחת בשורה הראשונה שיש בה משהו, עם עד שלושה רווחים לפניה (CommonMark 0.31.2, "Fenced code blocks").
_OPENING_FENCE_RE = re.compile(r"\A(?:[ \t]*\r?\n)* {0,3}(?:`{3,}|~{3,})")


def opens_with_fence(text: str) -> bool:
    """האם ``text`` נפתח בגדר של בלוק קוד, בכל שפה. טקסט כזה שחזר מהמודל בתוך גדר לא בהכרח נעטף: הגדר יכולה להיות שלו."""
    return _OPENING_FENCE_RE.match(text) is not None


def _closes(fence: str, close: str) -> bool:
    """האם ``close`` סוגר בלוק שנפתח ב-``fence``: אותו תו, ובאורך של הפותחת לפחות — הכלל של CommonMark לגדר סוגרת
    (0.31.2, "Fenced code blocks": *"at least as long as the opening code fence"*, ועד שלושה רווחים לפניה)."""
    return close[0] == fence[0] and len(close) >= len(fence)


def unwrapped(text: str) -> str:
    """``text`` בלי גדר הקוד שעוטפת אותו כולו (:data:`_WRAPPING_FENCE_RE`), או ``text`` כמו שהוא. רק כשהגדר בשורה
    האחרונה סוגרת את הפותחת (:func:`_closes`), ובתוך הגוף אין שורה שפותחת או סוגרת גדר באותו תו ובאורך הזה לפחות —
    אחרת זה לא בלוק אחד שעוטף הכול, אלא טקסט שמתחיל ונגמר בבלוקים. שורה עם ארבעה רווחים לפניה אינה גדר.

    **הגוף חוזר כמו שהוא**, עם ההזחה של השורה הראשונה ועם שורות ריקות בקצוות, ומי שקורא מחליט מה להוריד: ארבעה רווחים
    בתחילת מסמך הם בלוק קוד. גדר פותחת עם הזחה מורידה עד אותו מספר רווחים מכל שורה (CommonMark 0.31.2, "Fenced code
    blocks": *"up to N spaces of indentation are removed from each line of the content"*)."""
    match = _WRAPPING_FENCE_RE.match(text)
    if not match or not _closes(match.group("fence"), match.group("close")):
        return text
    fence = match.group("fence")
    body = match.group("body") or ""
    inner_fence = re.compile(rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}", re.MULTILINE)
    if inner_fence.search(body):
        return text
    indent = len(match.group("indent"))
    return re.sub(rf"^ {{1,{indent}}}", "", body, flags=re.MULTILINE) if indent else body
