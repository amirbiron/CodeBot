"""מדידה: כמה זמן לוקח ל"סכם את המסמך" לסכם מסמך אמיתי, מול המודל האמיתי — המקור של ``SUMMARY_DEADLINE_SECONDS`` ב-
``services/file_summary_service.py`` ושל ``SUMMARY_DEADLINE_MS`` ב-``webapp/static/js/md-summary.js``.

**איך.** הסקריפט מריץ את ``summarize`` של השירות — אותה הנחיה, אותו סדר הודעות ואותה קריאה למודל — על קובץ מהדיסק,
עם תקרה ארוכה בהרבה מזו שבקוד (:data:`MEASURE_DEADLINE_SECONDS`), כדי שהמדידה לא תיקטע בתקרה שהיא אמורה לקבוע. **התקרה
נאכפת באמת:** כשהסקריפט רץ כתוכנית הוא מחליף את ``socket`` ו-``ssl`` בגרסאות של gevent (:func:`patch_gevent`), כמו
ה-worker של הוובאפ, ו-``summarize`` בודק את זה בעצמו (``deadline_enforceable``) ומסרב בלעדיו
(``summary_needs_gevent``). לכל רמה
שביקשו הוא מדפיס שורת JSON אחת: כמה שניות, כמה תווים בסיכום, וסיבת העצירה של המודל. הסיכום עצמו לא מודפס.

**ההגדרות** — ``FILE_SUMMARY_API_KEY``, ``FILE_SUMMARY_BASE_URL``, ``FILE_SUMMARY_MODEL`` ו-
``FILE_SUMMARY_REASONING_EFFORT`` (רשות) — נקראות מהסביבה, כמו בוובאפ. המפתח אינו מודפס.

**הרצה:**
``python scripts/measure_file_summary_latency.py <קובץ> --level detailed --level balanced``
ועם ``--instructions "..."`` — טקסט חופשי שנכנס לפני המשפט של הרמה, כמו שהמשתמש כותב בשדה. קוד היציאה 1 כשאחת הרמות
נכשלה, ו-0 כשכולן סוכמו — כדי שהרצה שנכשלה לא תיראה כמדידה שהצליחה.

**המשפטים של הרמות** הם עותק של ``LEVELS`` ב-``md-summary.js``, שם הם מוגדרים (הדפדפן מכניס אותם לשדה). כאן הם רק כדי
שהבקשה תהיה זהה לזו שמשתמש שולח; ``tests/test_file_summary_service.py`` משווה בין שני העותקים.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

#: התקרה של המדידה עצמה, בשניות — ארוכה בהרבה מכל תקרה שהמדידה אמורה לקבוע.
MEASURE_DEADLINE_SECONDS = 900.0

#: המשפט של כל רמה, כמו ``LEVELS`` ב-``webapp/static/js/md-summary.js``.
LEVEL_INSTRUCTIONS: Dict[str, str] = {
    "concise": "כלול רק את המידע ההכרחי להבנת עיקרי המסמך.",
    "balanced": "כלול את כל הרעיונות והפרטים המהותיים, באורך המינימלי הנדרש להבנתם.",
    "detailed": "כלול את כל הרעיונות והפרטים המהותיים, וגם רעיונות משניים, הסברים, הקשרים ופרטים בעלי ערך.",
}


def measure(path: Path, level: str, instructions: str) -> Dict[str, object]:
    """סיכום אחד של ``path`` ברמה ``level``: השניות, מספר התווים וסיבת העצירה, או קוד הכשל."""
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from services import file_summary_service as svc
    from services import llm_call

    svc.SUMMARY_DEADLINE_SECONDS = MEASURE_DEADLINE_SECONDS
    svc.emit_event = lambda *args, **kwargs: None  # המדידה אינה שימוש אמיתי, ולא נרשמת כאירוע
    text = path.read_text(encoding="utf-8")
    seen: Dict[str, Optional[str]] = {}
    original = llm_call.call_model_answer

    def recording(*args, **kwargs):
        answer = original(*args, **kwargs)
        seen["finish_reason"] = answer.finish_reason
        return answer

    llm_call.call_model_answer = recording
    full = f"{instructions}\n{LEVEL_INSTRUCTIONS[level]}".strip()
    started = time.monotonic()
    try:
        result = svc.summarize(full, level, lambda: (text, path.name, "regular"), environ=os.environ)
        out: Dict[str, object] = {"ok": True, "summary_chars": len(result["summary"])}
    except svc.FileSummaryError as exc:
        out = {"ok": False, "code": exc.code, "detail": exc.detail}
    finally:
        llm_call.call_model_answer = original
    out.update({
        "model": os.environ.get("FILE_SUMMARY_MODEL", ""),
        "level": level,
        "document_bytes": len(text.encode("utf-8")),
        "seconds": round(time.monotonic() - started, 1),
        "finish_reason": seen.get("finish_reason"),
    })
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("path", type=Path, help="קובץ Markdown לסיכום")
    parser.add_argument("--level", action="append", choices=sorted(LEVEL_INSTRUCTIONS), required=True)
    parser.add_argument("--instructions", default="", help="טקסט חופשי שנכנס לפני המשפט של הרמה")
    args = parser.parse_args(argv)
    failed = 0
    for level in args.level:
        result = measure(args.path, level, args.instructions)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if result["ok"] is not True:
            failed += 1
    return 1 if failed else 0


def patch_gevent() -> None:
    """``gevent.monkey.patch_all()``, כמו ב-worker של הוובאפ: בלעדיו ``gevent.Timeout`` אינו יכול לקטוע קריאה מהרשת,
    ותקרת הזמן של המדידה אינה נאכפת. **רק כשהסקריפט רץ כתוכנית, ולא בייבוא:** ההחלפה משנה את ``socket`` ואת ``ssl`` של
    התהליך כולו, וטסט שמייבא את הסקריפט היה מחליף אותם לכל הבדיקות. ולפני כל ייבוא של ``ssl`` — ההנחיה של gevent
    24.11.1 (``gevent/monkey/__init__.py``: *"as early as possible"*), ולכן לפני ``main``, שמייבא את השירות. גם סקריפט
    המדידה של ההוראות שבמסמך (``scripts/measure_file_summary_injection.py``) קורא לה."""
    from gevent import monkey

    monkey.patch_all()


if __name__ == "__main__":
    patch_gevent()
    raise SystemExit(main())
