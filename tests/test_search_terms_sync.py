"""הכלל של "מילה שלמה" בחיפוש "טקסט" — אותן מילים, אותם מונחים, בשרת ובדפדפן.

השרת מוצא קובץ לפי ``_token_search_terms`` (``search_engine.py``), והכרטיס מסמן את המילה בעמוד המרונדר לפי העותק
שלו ב-``webapp/static/js/utils/search-terms.js``. שני העותקים בשתי שפות, ואין קבוע שהם יכולים לחלוק — לכן הטסט הזה
מריץ את שניהם על אותה רשימה ומשווה (``RECURRING-PATTERNS.md`` R6: עותק שני בלי מנגנון שמגלה סחיפה הוא הממצא).

מדולג כשאין ``node``, כמו ``tests/test_search_excerpt_block_oracle.py``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import search_engine as se

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "webapp" / "static" / "js" / "utils" / "search-terms.js"

#: מילים בכל הצורות שהכלל מכיר: שמות בקוד, ראשי תיבות, ספרות, אותיות שימוש בעברית, אותיות לא לטיניות ואסטרליות.
TOKENS = [
    "port", "report", "import", "width", "id", "user_id", "getUserId", "XMLParser", "v2token", "__init__",
    "HTTPServerError", "a_b_c", "x", "ab", "ABC", "camelCaseWithABBRAndMore2Go", "snake__double", "_private",
    "קובץ", "הקובץ", "שבקובץ", "ושבקובץ", "וכשבקובץ", "מים", "ים", "ב", "בב", "של", "file_הקובץ", "קובץ_חדש",
    "İstanbul", "ΣΟΦΟΣ", "Straße", "日本語", "𝒳𝒴", "𝒳", "١٢٣", "ⅫMore", "ǅungla", "x1Y2z3",
]

JS = """
const fs = require('fs'); const vm = require('vm');
const window = {}; const module = { exports: {} };
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { window, module, Array });
const tokens = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(tokens.map((t) => window.SearchTerms.termsOf(t))));
"""


def test_the_browser_copy_finds_the_same_terms_as_the_server():
    node = shutil.which("node")
    if node is None:
        pytest.skip("אין node בסביבה")
    run = subprocess.run([node, "-e", JS, str(SCRIPT)], input=json.dumps(TOKENS), capture_output=True, text=True,
                         timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    browser = json.loads(run.stdout)
    server = [sorted(se._token_search_terms(token)) for token in TOKENS]
    assert dict(zip(TOKENS, browser)) == dict(zip(TOKENS, server))


def test_the_word_regex_is_the_server_word_regex():
    """``WORD_RE`` בדפדפן הוא ``\\w`` של פייתון: אותן מילים בטקסט מעורב."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("אין node בסביבה")
    text = "port=report; getUserId(); שבקובץ-חדש 𝒳𝒴 ١٢٣ İstanbul ⅫMore a_b-c"
    script = (
        "const re=/[\\p{L}\\p{N}_]+/gu; process.stdout.write(JSON.stringify([...process.argv[1].matchAll(re)]"
        ".map(m=>m[0])))"
    )
    run = subprocess.run([node, "-e", script, text], capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == se._WORD_RE.findall(text)
    source = SCRIPT.read_text(encoding="utf-8")
    assert "var WORD_RE = /[\\p{L}\\p{N}_]+/gu;" in source, "WORD_RE בקובץ השתנה, והבדיקה הזו כבר לא בודקת אותו"
