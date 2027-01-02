import hashlib
import os

import pytest

from utils import TextUtils, SecurityUtils, FileUtils


def test_truncate_text_basic():
    text = "abcdef"
    assert TextUtils.truncate_text(text, max_length=10) == "abcdef"
    assert TextUtils.truncate_text(text, max_length=5) == "ab..."


def test_escape_markdown_v2_and_v1():
    s = "a_b[c](d)"
    out_v2 = TextUtils.escape_markdown(s, version=2)
    assert out_v2 == "a\\_b\\[c\\]\\(d\\)"
    out_v1 = TextUtils.escape_markdown(s, version=1)
    # לוכסן לפני תו אחר נשאר בהודעה: ב-V1 טלגרם מסיר אותו רק לפני קו תחתון, כוכבית, גרש הפוך ו-``[``.
    assert out_v1 == "a\\_b\\[c](d)"
    assert TextUtils.escape_markdown("fix (a\\b)", version=1) == "fix (a\\b)"


@pytest.mark.parametrize("text", ["\\_", "\\*", "\\`", "\\[", "C:\\_x\\\\[y](z)\\*", "\\", "a_b*c`d[e]"])
def test_escape_markdown_v1_shows_the_text_as_it_was_typed(text):
    """גם כשהמשתמש כתב לוכסן לפני תו מיוחד. הפענוח כאן הוא הכלל של טלגרם: לוכסן נבלע רק לפני ארבעת התווים
    (``parse_markdown`` ב-``td/telegram/MessageEntity.cpp``), משמאל לימין."""
    shown, rest = "", TextUtils.escape_markdown(text, version=1)
    while rest:
        if rest[0] == "\\" and rest[1:2] and rest[1] in "_*`[":
            rest = rest[1:]
        else:
            assert rest[0] not in "_*`[", "סימון פתוח"
        shown, rest = shown + rest[0], rest[1:]
    assert shown == text


def test_clean_filename_and_hashtags_and_highlight():
    assert TextUtils.clean_filename("a:b/c*d?e|f.txt") == "a_b_c_d_e_f.txt"
    assert TextUtils.extract_hashtags("hello #tag1 and #tag2!") == ["tag1", "tag2"]
    assert TextUtils.highlight_text("Hello World", "world") == "Hello **World**"


def test_format_file_size_and_pluralize_hebrew():
    assert TextUtils.format_file_size(999) == "999 B"
    assert TextUtils.format_file_size(1024) == "1.0 KB"
    assert TextUtils.format_file_size(1024 * 1024) == "1.0 MB"
    assert TextUtils.pluralize_hebrew(1, "קובץ", "קבצים") == "1 קובץ"
    assert TextUtils.pluralize_hebrew(2, "קובץ", "קבצים") == "2 קבצים"
    assert TextUtils.pluralize_hebrew(3, "קובץ", "קבצים") == "3 קבצים"


def test_security_utils_hash_and_validate_and_sanitize():
    content = "hello"
    expected_sha256 = hashlib.sha256(content.encode()).hexdigest()
    assert SecurityUtils.hash_content(content, "sha256") == expected_sha256
    assert SecurityUtils.validate_user_input("ok text", max_length=5) is False
    assert SecurityUtils.validate_user_input("ok", max_length=5) is True
    assert (
        SecurityUtils.validate_user_input(
            "password=123", max_length=100, forbidden_patterns=["password"]
        )
        is False
    )
    sanitized = SecurityUtils.sanitize_code("print('x'); exec('rm -rf /')")
    assert "exec" not in sanitized.lower()


def test_file_utils_extension_and_mime():
    assert FileUtils.get_file_extension("note.TXT").lower() == ".txt"
    assert FileUtils.get_mime_type("note.txt") == "text/plain"


def test_tg_emoji_with_and_without_id():
    """tg_emoji: עם ID → תג tg-emoji עם fallback בפנים; בלי ID (None/ריק) → ה-fallback עצמו."""
    from utils import tg_emoji
    assert tg_emoji("5069094945915142952", "📁") == '<tg-emoji emoji-id="5069094945915142952">📁</tg-emoji>'
    assert tg_emoji(None, "📁") == "📁"
    assert tg_emoji("", "📁") == "📁"
