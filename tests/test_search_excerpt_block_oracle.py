"""הגבולות של הבלוקים בפרסר של הקטעים זהים לאלה של הרינדור בדפדפן — אותם מסמכים, שני הצדדים, כל בלוק.

**למה.** הקטע בכרטיס של קובץ Markdown נחתך לפי היחידות שהפרסר בשרת מוצא (``services/search_excerpt.py``), ומרונדר
בדפדפן ב-markdown-it של ``live-preview.js``. בלוק שהשרת רואה אחרת מהדפדפן הוא קטע שנחתך באמצע בלוק — למשל ``:::``
סוגר שמופיע כשורה בתוך טבלה. ``mdit_py_plugins`` אינו מספיק כאן: האלרטים ``!!!`` בדפדפן הם קופסה מגודרת, ושם הם
python-markdown עם הזחה. לכן הכללים הועתקו מהתוספים של הדפדפן, והאורקל הוא markdown-it עצמו מ-``node_modules``
(``tests/excerpt_block_oracle.mjs``), עם אותם תוספים ואותן אפשרויות.

**מה משווים.** לכל מסמך: רשימת הבלוקים שיש להם ``map`` — רמה ושורת התחלה וסוף — בסדר שלהם. הערות שוליים לא נכנסות:
markdown-it מעביר את הבלוקים שלהן לסוף המסמך, וכאן הן מסומנות כשורות בלי טוקן (``gap``). מה שהבדל בהן היה עושה לקטע
— כלום: הגדרה של הערת שוליים לא נבחרת כיחידה, אלא נכנסת עם השורות שסביבה.

**הקורפוס:** צורות שנכתבו לכל כלל שהועתק — כולל המקרים שבהם התוספים בדפדפן נבדלים זה מזה — וכל קובצי ה-``.md`` בריפו.
מדולג כשאין ``node`` (כלי מקומי, כמו Chromium בבדיקות הדפדפן): ב-CI הוא מותקן בכל runner של ``ubuntu-24.04``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from services import md_parser
from services import search_excerpt as sx

#: השוואה לאורקל — המסלול ``md_heavy`` ב-CI, כמו ``tests/test_md_parser_oracle.py`` (``docs/testing.rst``).
pytestmark = pytest.mark.md_heavy

ROOT = Path(__file__).resolve().parent.parent
ORACLE = ROOT / "tests" / "excerpt_block_oracle.mjs"

SHAPES = [
    # קופסאות
    "::: note\nתוכן\n:::\n",
    "::: note כותרת\n| א | ב |\n|---|---|\n| 1 | 2 |\n:::\nאחרי\n",
    "::: details סגור\n- א\n- ב\n:::\n",
    "::: note\nלא נסגר\n\nעוד\n",
    ":::: note\n::: tip\nפנימי\n:::\n::::\n",
    "::: note\n    :::\nעדיין בפנים\n:::\n",
    "::: noteא\nלא קופסה בדפדפן?\n:::\n",
    "::: notes\nלא קופסה\n:::\n",
    "::: NOTE\nרישיות\n:::\n",
    "::: note-x\nגבול מילה\n:::\n",
    "- פריט\n  ::: note\n  בתוך פריט\n  :::\n- עוד\n",
    "> ::: note\n> בציטוט\n> :::\n",
    "פסקה\n::: note\nקוטעת פסקה\n:::\n",
    "::: note\n::: \nסגירה קצרה\n:::\n",
    "::: warning\n```\n:::\n```\n:::\n",
    # אלרטים
    "!!! note\nתוכן\n!!!\n",
    "!!! tip כותרת ארוכה\n- א\n!!!\n",
    "!!! unknown\nלא אלרט\n!!!\n",
    "!!! note\nלא נסגר\n\nעוד\n",
    "    !!! note\nמוזח\n!!!\n",
    "!!!! note\n!!!\nקצר מדי\n!!!!\n",
    "פסקה\n!!! note\nקוטע\n!!!\n",
    "!!! note\n| א |\n|---|\n| 1 |\n!!!\n",
    "!!!note\nבלי רווח\n!!!\n",
    # נוסחאות
    "$$\nx^2\n$$\n",
    "$$x$$\n",
    "$$ x\n\ny $$\n",
    "$$$\nלא\n$$$\n",
    "$$\nלא נסגר\n",
    "    $$\nמוזח\n$$\n",
    "- $$\n  x\n  $$\n",
    "פסקה\n$$\nx\n$$\n",
    "$$ \\$$ \\\\ $$\n",
    "$$ x $$ עוד\n",
    "$$\n   \n$$\n",
    # תוכן עניינים
    "[[toc]]\n\nטקסט\n",
    "פסקה\n[[toc]]\nעוד\n",
    "${toc}\n",
    "[[_toc_]] אחרי\n",
    "> [[toc]]\n",
    # הערות שוליים והגדרות
    "טקסט[^1]\n\n[^1]: הערה\n    המשך\n\nאחרי\n",
    "[ref]: https://x.y\n\n[a][ref]\n",
    # כללי
    "# כותרת\nפסקה\n\nכותרת\n===\n\n---\nfront: matter\n---\n",
    "<details>\n## כותרת\n</details>\n",
    "| א | ב |\n|---|---|\n| 1 | 2 |\n---\n",
    "> ציטוט\nעצל\n> עוד\n\n- א\n\n  ב\n- ג\n",
    "1. א\n   - ב\n10. ג\n   - ד\n",
    "```\nלא נסגר\n",
    "    קוד מוזח\n\n***\n",
]


def _repo_markdown_files() -> list:
    files = []
    for path in sorted(ROOT.rglob("*.md")):
        if "node_modules" in path.parts or ".git" in path.parts:
            continue
        try:
            files.append(path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
    return files


def _ours(doc: str):
    tokens = md_parser.parse_tokens_capped(sx._EXCERPT_MD, doc, {}, max_lines=None, max_tokens=None)
    return [
        [t.level, t.map[0], t.map[1]]
        for t in tokens
        if t.map and t.nesting >= 0 and t.block and t.type != "inline"
        and not t.type.startswith("footnote") and t.type != "toc_open"
    ]


def _browser(docs: list) -> list:
    node = shutil.which("node")
    if node is None:
        pytest.skip("אין node בסביבה — האורקל של הדפדפן רץ ב-node")
    run = subprocess.run([node, str(ORACLE)], input=json.dumps(docs), capture_output=True, text=True,
                         cwd=ROOT, timeout=300, check=False)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.mark.parametrize("corpus", ["shapes", "repo"])
def test_the_blocks_are_the_blocks_of_the_browser(corpus):
    docs = SHAPES if corpus == "shapes" else [d for d in _repo_markdown_files() if "\r" not in d.replace("\r\n", "\n")]
    assert docs
    browser = _browser(docs)
    mismatches = [(i, docs[i][:200], ours, theirs) for i, (ours, theirs) in
                  enumerate(zip((_ours(d) for d in docs), browser)) if ours != theirs]
    assert not mismatches, json.dumps(mismatches[:3], ensure_ascii=False, indent=1)


def test_no_other_plugin_of_the_renderer_adds_block_rules():
    """תוסף חדש ב-``live-preview.js`` שמוסיף כלל בלוק היה משנה את הגבולות בדפדפן בלי שהשרת יידע. רשימת התוספים
    כאן היא מה שהפרסר של הקטעים והאורקל מכירים; תוסף שלא ברשימה מפיל את הטסט, עד שבודקים אותו ומעדכנים שלושתם."""
    source = (ROOT / "webapp/static/js/live-preview.js").read_text(encoding="utf-8")
    used = sorted(set(re.findall(r"md\.use\(([A-Za-z.]+)", source)))
    assert used == sorted({
        "containerPlugin",              # ``:::`` — הועתק (``_fenced_block_rule``)
        "window.MdAutoDirPlugin",       # מאפיינים בלבד
        "window.MdHeadingLevel.plugin",  # לא בווריאנט של הכרטיסים, ובלי כללי בלוק
        "window.MdLinkTargetPlugin",    # רינדור קישור
        "window.MdLinkifyPlugin",       # בתוך שורה
        "window.MdMarkPlugin",          # בתוך שורה
        "window.MdMathPlugin",          # ``$$`` — הועתק (``_math_block``)
        "window.MdSourceLines.plugin",  # מאפיינים, לא בווריאנט של הכרטיסים
        "window.markdownitAdmonition",  # ``!!!`` — הועתק
        "window.markdownitAnchor",      # core
        "window.markdownitEmoji",       # core ובתוך שורה
        "window.markdownitFootnote",    # mdit_py_plugins.footnote
        "window.markdownitTaskLists",   # core
        "window.markdownitTocDoneRight",  # ``[[toc]]`` — הועתק (``_toc_block``)
    }), used
    for name in ("md-mark-plugin", "md-linkify-plugin", "md-link-target-plugin", "md-auto-dir-plugin",
                 "md-heading-level-plugin", "md-source-lines-plugin"):
        text = (ROOT / f"webapp/static/js/{name}.js").read_text(encoding="utf-8")
        assert "block.ruler" not in text, f"{name}.js מוסיף כלל בלוק — צריך להעתיק אותו ל-search_excerpt"
