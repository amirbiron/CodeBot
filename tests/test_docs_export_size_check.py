"""הבדיקה שקובץ הייצוא של אתר התיעוד נכנס לוובאפ — ``scripts/docs_export_size_check.py``, שרץ בבנייה של כל PR.

ב-2.1.2027 הקובץ עבר את התקרה אחרי מיזוג, וה-CI של ה-PR היה ירוק. מתי הצעד מכשיל ומתי רק מתריע, ומה רץ אחריו, נבדק ב-
``tests/test_docs_pipeline_alerts.py``.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import docs_export_size_check as check  # noqa: E402
from services import docs_export_client as client  # noqa: E402
from services import docs_search_contract as contract  # noqa: E402
# ‏``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from test_docs_export_client import _bytes as export_bytes, _document as export_document  # noqa: E402

LIMIT = contract.EXPORT_MAX_BYTES


@pytest.mark.parametrize(
    "size, level",
    [(1, "ok"), (int(LIMIT * check.WARN_SHARE), "ok"), (int(LIMIT * check.WARN_SHARE) + 1, "warning"), (LIMIT, "warning"), (LIMIT + 1, "error")],
)
def test_the_level_for_each_size(size, level):
    assert check.verdict(size)[0] == level


def test_the_build_and_the_webapp_draw_the_line_at_the_same_byte(monkeypatch):
    """קובץ תקין בדיוק בגודל התקרה נקרא בוובאפ ועובר בבנייה, ואותו קובץ עם בית אחד יותר נדחה בשניהם. בלי זה ה-PR היה ירוק
    והוובאפ מסרב. הבית הנוסף הוא רווח בסוף, שלא משנה את התוכן."""
    export = export_bytes(export_document())
    limit = len(export)
    monkeypatch.setattr(client, "EXPORT_MAX_BYTES", limit)

    def fetch(body: bytes):
        transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
        with client.new_export_http_client(transport=transport) as http:
            return client.fetch_export(http)

    assert fetch(export).byte_count == limit and check.verdict(limit, limit)[0] != "error"
    with pytest.raises(client.ExportFetchError) as raised:
        fetch(export + b" ")
    assert raised.value.code == client.EXPORT_TOO_LARGE and check.verdict(limit + 1, limit)[0] == "error"


@pytest.fixture
def site(tmp_path, monkeypatch):
    """אתר שנבנה, והקבצים של GitHub Actions. הקובץ דליל, כדי לא לכתוב מגה-בייטים."""
    github = {name: tmp_path / name for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    for name, path in github.items():
        path.touch()
        monkeypatch.setenv(name, str(path))
    export = tmp_path / "html" / contract.EXPORT_PATH
    export.parent.mkdir(parents=True)

    def build(size: int):
        with export.open("wb") as stream:
            stream.truncate(size)
        code = check.main([str(tmp_path / "html")])
        return code, *(path.read_text(encoding="utf-8") for path in github.values())

    return build


def test_a_file_that_fits_says_how_much_is_left_and_nothing_else(site, capsys):
    code, output, summary = site(4_944_583)
    assert (code, output, summary) == (0, "", "")
    assert f"{LIMIT - 4_944_583:,}" in capsys.readouterr().out


def test_a_file_that_is_almost_too_large_is_a_warning_and_passes(site, capsys):
    code, output, summary = site(LIMIT - 5)
    assert code == 0 and output == "" and "נשארו 5 בתים" in summary
    assert "::warning title=Docs export size::" in capsys.readouterr().out


def test_a_file_that_is_too_large_fails_and_says_what_to_do(site, capsys):
    code, output, summary = site(LIMIT + 20_497)
    assert code == 1 and "20,497" in summary
    # ההודעה היא שורה אחת ב-``$GITHUB_OUTPUT``, והצעד שאחריה שולח אותה לטלגרם
    name, _, message = output.removesuffix("\n").partition("=")
    assert name == "message" and "\n" not in message
    assert "EXPORT_MAX_BYTES" in message and "scripts/measure_docs_index_memory.py" in message
    # ``%`` הוא תו של קידוד בפקודות של GitHub, והיה נבלע בהודעה
    command = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("::error"))
    assert command.endswith(message) and "%" not in message


def test_a_site_without_an_export_is_not_a_pass_and_the_alert_says_why(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    assert check.main([str(tmp_path)]) == 2
    message = (tmp_path / "output").read_text(encoding="utf-8")
    assert message.startswith("message=") and contract.EXPORT_PATH in message and "גדול" not in message


def test_the_places_the_message_sends_to_exist():
    for path in ("services/docs_search_contract.py", "scripts/measure_docs_index_memory.py"):
        assert path in check.HOW_TO_RAISE and (ROOT / path).is_file()


def test_the_script_runs_without_any_installed_package(tmp_path):
    """הבנייה של האתר מתקינה רק את התלויות של התיעוד. ``-S`` — בלי ``site-packages``."""
    export = tmp_path / contract.EXPORT_PATH
    export.parent.mkdir(parents=True)
    export.write_bytes(b"{}")
    finished = subprocess.run(
        [sys.executable, "-S", str(ROOT / "scripts" / "docs_export_size_check.py"), str(tmp_path)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert finished.returncode == 0, finished.stderr
