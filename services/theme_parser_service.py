"""
Theme Parser Service
מפרסר ערכות נושא מפורמטים שונים ומייצר CSS Variables

⚠️ אבטחה:
- אין לאפשר ערכי CSS מסוכנים (url/expression/javascript וכו')
- ולידציה מוגבלת במכוון ל-Hex/RGB/RGBA בלבד כדי לצמצם סיכוני CSS injection
"""

from __future__ import annotations

import json
import logging
import re
from typing import NamedTuple, Optional

logger = logging.getLogger(__name__)

# ==========================================
# 🔒 SECURITY: Regex לוולידציה של צבעים
# ==========================================
# ⚠️ אזהרה חשובה: ה-Regex הזה מכוון להיות **מגביל**.
# אל תרחיב אותו לקבל פורמטים נוספים ללא בדיקה קפדנית!
#
# מאפשר **רק**:
#   - Hex: #fff, #ffff, #ffffff, #ffffffff
#   - RGB: rgb(r, g, b)
#   - RGBA: rgba(r, g, b, a)
# ==========================================
_RGB_COMPONENT_REGEX = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"  # 0..255
_RGBA_ALPHA_REGEX = r"(?:0(?:\.\d+)?|1(?:\.0+)?|\.\d+)"  # 0..1 (כולל 1.0, .5)

# ⚠️ שים לב: חייב להיות מסונכרן עם normalize_color_to_rgba (כל מה שמאושר כאן חייב להינרמל בהצלחה)
VALID_COLOR_REGEX = re.compile(
    rf"^(?:"
    rf"(?:#[0-9a-fA-F]{{3}}|#[0-9a-fA-F]{{4}}|#[0-9a-fA-F]{{6}}|#[0-9a-fA-F]{{8}})"  # hex: 3/4/6/8
    rf"|rgb\(\s*{_RGB_COMPONENT_REGEX}\s*,\s*{_RGB_COMPONENT_REGEX}\s*,\s*{_RGB_COMPONENT_REGEX}\s*\)"
    rf"|rgba\(\s*{_RGB_COMPONENT_REGEX}\s*,\s*{_RGB_COMPONENT_REGEX}\s*,\s*{_RGB_COMPONENT_REGEX}\s*,\s*{_RGBA_ALPHA_REGEX}\s*\)"
    rf")$"
)

# ערך blur (px) - נדרש עבור --glass-blur במערכת הקיימת
_VALID_PX_REGEX = re.compile(r'^\d{1,3}(\.\d{1,2})?px$')

# רשימה לבנה של משתני CSS מותרים - אל תוסיף משתנים ללא בדיקה
# ⚠️ הרשימה מסונכרנת עם מסמך הארכיטקטורה: docs/webapp/theming_and_css.rst
# docs:theme-variables-whitelist:start — הרשימה מוטמעת בתיעוד (docs/webapp/custom_themes_guide.rst); אל תסיר את הסימון
ALLOWED_VARIABLES_WHITELIST = frozenset([
    # Level 1 - Primitives
    "--primary", "--primary-hover", "--primary-light",
    "--secondary",
    "--success", "--warning", "--error",
    "--danger-bg", "--danger-border", "--text-on-warning",
    "--glass", "--glass-blur", "--glass-border", "--glass-hover",

    # Level 2 - Semantic Tokens (רקעים וטקסט)
    "--bg-primary", "--bg-secondary", "--bg-tertiary",
    "--text-primary", "--text-secondary", "--text-muted",
    "--border-color", "--shadow-color",
    "--card-bg", "--card-border",
    "--navbar-bg",
    "--input-bg", "--input-border",
    "--link-color",
    "--code-bg", "--code-text", "--code-border",

    # Level 2 - כפתורים (Button Tokens)
    "--btn-primary-bg", "--btn-primary-color", "--btn-primary-border", "--btn-primary-shadow",
    "--btn-primary-hover-bg", "--btn-primary-hover-color",

    # Level 2 - Markdown & Split View
    "--md-surface", "--md-text",
    "--split-preview-bg", "--split-preview-meta", "--split-preview-placeholder",

    # Level 2 - Markdown Enhanced (inline code, tables, mermaid)
    "--md-inline-code-bg", "--md-inline-code-border", "--md-inline-code-color",
    "--md-table-bg", "--md-table-border", "--md-table-header-bg",
    "--md-mermaid-bg",

    # Level 3 - Collections
    # מאפשר לערכה בודדת לקבוע את צבע שמות הקבצים בכרטיס אוסף, בלי שהדבר
    # ישפיע על ערכות אחרות. ראו את וו הדריסה ב-webapp/static/css/collections.css.
    "--collections-link-override",

    # Level 3 - Global Search
    # מאפשר לערכה בודדת לקבוע את צבע הטקסט בהצעות ההשלמה של החיפוש הגלובלי.
    # אותו מסלול בדיוק: ההצעות הן <a>, ולכן [data-theme="custom"] a צובע אותן
    # ב---primary על רקע לבן קבוע. ראו את וו הדריסה ב-
    # webapp/static/css/global_search.css.
    "--search-suggestion-text-override",

    # Level 3 - Repo Browser (Markdown preview)
    # מאפשר לערכה בודדת לקבוע את הרקע ואת הגבול של בלוקי הקוד בתצוגת ה-Markdown של
    # דפדפן הריפו, בלי שהדבר ישפיע על ערכות אחרות. ראו את וו הדריסה ב-
    # webapp/static/css/markdown-preview.css.
    "--repo-md-code-block-bg-override",
    "--repo-md-code-block-border-override",

    # Level 3 - Primary buttons
    # מאפשר לערכה בודדת לקבוע את צבע הטקסט של כפתור primary בכל מקום שבו הוא נצבע
    # היום ב---primary: כפתור שהוא <a> (דרך [data-theme="custom"] a), הכפתורים "ערוך"
    # ו"העתק קוד", ומצבי פוקוס/לחיצה. ראו את וו הדריסה ב-webapp/static/css/dark-mode.css,
    # בבלוק primary-btn-states-custom-type ב-webapp/templates/base.html, וב-
    # webapp/templates/view_file.html.
    "--btn-primary-text-override",

    # Level 3 - ערכה מיובאת בהירה
    # הרכיבים האלה צבועים בצבעים קבועים לרקע כהה (לבן שקוף, טקסט כמעט לבן), כמו כל ערכה
    # מיובאת, ולערכה בהירה אין דרך לקבוע אותם. כל טוקן נקרא בכלל שצובע היום את הרכיב, עם
    # fallback לערך שנצבע בו היום:
    # - שדות טופס: .form-field ב-webapp/static/css/file-editor.css (עריכה והעלאה), וה-style
    #   של שדות הסינון ב-webapp/templates/files.html ושל השדה ותיבות הבחירה ב-webapp/templates/settings.html.
    # - הפיד והפוש בדשבורד: .timeline-item, .timeline-group, .timeline-badge-*, .status-*
    #   ב-webapp/templates/dashboard.html.
    # - שורת החיפוש בתצוגת ה-Markdown: .md-search-capsule ב-webapp/templates/md_preview.html, ובתצוגת הקוד
    #   .search-capsule ב-webapp/templates/view_file.html.
    # - "שולחן עבודה" בעמוד הקבצים: .workspace-btn ב-webapp/templates/base.html.
    # - הכפתורים שמעל העורך: .btn-switch-editor ו-.btn-editor-clip ב-webapp/static/css/codemirror-custom.css,
    #   ו-.md-toolbar-trigger ב-webapp/static/css/markdown-toolbar.css.
    # - סרגל החיפוש ומלבני הפרטים בתצוגת הקוד: .editor-toolbar, .search-capsule, .icon-btn, .search-count,
    #   .divider, .fullscreen-btn ו-.meta-item ב-webapp/templates/view_file.html.
    # - כרטיס בתוך כרטיס: ה-style של ה-.glass-card הפנימיים ב-webapp/templates/settings.html וב-
    #   webapp/templates/settings_push_debug.html.
    "--form-field-border-override",
    "--form-field-bg-override",
    "--form-field-focus-border-override",
    "--timeline-block-bg-override",
    "--timeline-item-border-override",
    "--timeline-badge-text-override",
    "--status-pill-text-override",
    "--md-search-capsule-border-override",
    "--workspace-btn-bg-override",
    "--workspace-btn-border-override",
    "--editor-btn-text-override",
    "--editor-btn-bg-override",
    "--editor-btn-border-override",
    "--editor-btn-hover-bg-override",
    "--editor-switch-btn-bg-override",
    "--editor-switch-btn-hover-bg-override",
    "--code-toolbar-bg-override",
    "--code-toolbar-border-override",
    "--code-toolbar-hover-bg-override",
    "--code-toolbar-text-override",
    "--code-search-capsule-bg-override",
    "--code-search-capsule-focus-border-override",
    "--file-meta-item-bg-override",
    "--nested-card-bg-override",

    # Level 3 - צבעי המסמך (תצוגת ה-Markdown והתצוגה החיה)
    # התצוגה המרונדרת של VS Code צובעת כותרות והדגשה ב-editor.foreground, בלי מפתח משלהן, ולכן אין להם מקור
    # בקובץ ערכה: ערכה בודדת מצהירה עליהם בבלוק variables שלה. ראו את וו הדריסה ב-
    # webapp/static/css/md-content-colors.css ("צבעי המסמך" וכלל הציטוט).
    "--md-heading-color-override",
    "--md-subheading-color-override",
    "--md-strong-color-override",
    "--md-inline-code-color-override",
    "--md-blockquote-border-override",

    # Level 3 - שם הקובץ ותיאורו (כרטיס הקובץ בעמוד הקבצים, ובראש תצוגת הקוד, ה-Markdown וה-HTML)
    # בערכה מיובאת השם נצבע בכלל הכותרות של dark-mode.css, התיאור בכלל הפסקאות, והשורות, הגודל והתאריכים
    # בכרטיס יורשים את צבע הטקסט — כלומר הכול באותו צבע כשהערכה נותנת ל---text-primary ול---text-secondary
    # אותו ערך. ערכה בודדת מצהירה על צבעים לשם, לתיאור ולמטא בבלוק variables שלה. ראו את וו הדריסה ב-
    # webapp/static/css/dark-mode.css (.file-name-text, .file-description-text, .file-card-meta).
    "--file-name-color-override",
    "--file-description-color-override",
    "--file-card-meta-color-override",
])
# docs:theme-variables-whitelist:end


# מיפוי בין VS Code keys לבין CSS Variables שלנו
# ⚠️ הערה: חלק מהמפתחות ממופים לרשימה של משתנים (כאשר ערך אחד צריך למלא כמה טוקנים)
VSCODE_TO_CSS_MAP = {
    # רקעים - editor.background ממלא גם את --md-surface למניעת "לבן מסנוור" ב-Markdown
    "editor.background": ["--bg-primary", "--md-surface"],
    "sideBar.background": "--bg-secondary",
    "activityBar.background": "--bg-tertiary",
    "tab.activeBackground": "--bg-primary",
    "input.background": "--input-bg",
    "dropdown.background": "--bg-secondary",
    "panel.background": "--bg-secondary",

    # טקסט - editor.foreground ממלא גם את --md-text לעקביות ב-Markdown Preview
    "editor.foreground": ["--text-primary", "--md-text"],
    "sideBar.foreground": "--text-secondary",
    "descriptionForeground": "--text-muted",
    "input.foreground": "--text-primary",

    # כפתורים (Level 2 Tokens) - לא משתמשים ב---primary הגנרי!
    # button.background ממלא גם את הגבול למניעת אי-תאימות ויזואלית
    "button.background": ["--btn-primary-bg", "--btn-primary-border"],
    "button.foreground": "--btn-primary-color",
    "button.hoverBackground": "--btn-primary-hover-bg",
    "focusBorder": "--primary",
    "textLink.foreground": "--link-color",
    "textLink.activeForeground": "--primary-hover",

    # גבולות
    "input.border": "--input-border",
    "panel.border": "--border-color",
    "sideBar.border": "--border-color",
    "tab.border": "--border-color",
    "activityBar.border": "--border-color",

    # סטטוסים ושגיאות - שימוש ב---danger-bg לפי ארכיטקטורת הטוקנים
    "notificationsErrorIcon.foreground": ["--error", "--danger-bg"],
    "notificationsWarningIcon.foreground": "--warning",
    "notificationsInfoIcon.foreground": "--primary",
    "testing.iconPassed": "--success",
    "testing.iconFailed": "--error",
    "editorError.foreground": "--error",
    "editorWarning.foreground": "--warning",

    # קוד
    "terminal.background": "--code-bg",
    "terminal.foreground": "--code-text",

    # Navbar / Header
    "titleBar.activeBackground": "--navbar-bg",
    "titleBar.inactiveBackground": "--navbar-bg",
    "statusBar.background": "--navbar-bg",

    # Cards
    "editorWidget.background": "--card-bg",
    "editorHoverWidget.background": "--card-bg",
}


# ערכי fallback למקרה שחסרים
# מסונכרן עם מסמך הארכיטקטורה: docs/webapp/theming_and_css.rst
FALLBACK_DARK = {
    # רקעים וטקסט
    "--bg-primary": "#1e1e1e",
    "--bg-secondary": "#252526",
    "--bg-tertiary": "#333333",
    "--text-primary": "#d4d4d4",
    "--text-secondary": "#9d9d9d",
    "--text-muted": "#6d6d6d",

    # צבעי מותג
    "--primary": "#569cd6",
    "--primary-hover": "#6cb6ff",
    "--primary-light": "#569cd626",

    # גבולות וצללים
    "--border-color": "#474747",
    "--shadow-color": "rgba(0, 0, 0, 0.4)",

    # סטטוסים (Level 1)
    "--success": "#4ec9b0",
    "--warning": "#dcdcaa",
    "--error": "#f44747",
    "--danger-bg": "#f44747",
    "--danger-border": "#d32f2f",
    "--text-on-warning": "#1a1a1a",

    # קוד
    "--code-bg": "#1e1e1e",
    "--code-text": "#d4d4d4",
    "--code-border": "#474747",

    # UI elements
    "--link-color": "#569cd6",
    "--navbar-bg": "#323233",
    "--card-bg": "#252526",
    "--card-border": "#474747",
    "--input-bg": "#3c3c3c",
    "--input-border": "#474747",

    # כפתורים (Level 2)
    "--btn-primary-bg": "#569cd6",
    "--btn-primary-color": "#ffffff",
    "--btn-primary-border": "#569cd6",
    "--btn-primary-shadow": "rgba(86, 156, 214, 0.3)",
    "--btn-primary-hover-bg": "#6cb6ff",
    "--btn-primary-hover-color": "#ffffff",

    # Markdown & Split View (Level 2)
    "--md-surface": "#1e1e1e",
    "--md-text": "#d4d4d4",

    # Glass (Level 1)
    "--glass": "rgba(255, 255, 255, 0.05)",
    "--glass-border": "rgba(255, 255, 255, 0.1)",
    "--glass-hover": "rgba(255, 255, 255, 0.08)",
    "--glass-blur": "20px",

    # Split View (Level 2 subset for this guide)
    # ``--split-preview-bg`` צובע את התצוגה החיה רק במצבי קוד ו-HTML. במצב Markdown היא על הנייר של
    # המסמך (``--md-paper-bg`` ב-``webapp/static/css/md-content-colors.css``), שנגזר מ-``--bg-primary``
    # — ``editor.background`` של הערכה — ולכן הערך הקבוע כאן לא חל עליה שם.
    "--split-preview-bg": "#1e1e1e",
    "--split-preview-meta": "#9d9d9d",
    "--split-preview-placeholder": "#6d6d6d",
}

FALLBACK_LIGHT = {
    # רקעים וטקסט
    "--bg-primary": "#ffffff",
    "--bg-secondary": "#f3f3f3",
    "--bg-tertiary": "#e5e5e5",
    "--text-primary": "#333333",
    "--text-secondary": "#616161",
    "--text-muted": "#9e9e9e",

    # צבעי מותג
    "--primary": "#007acc",
    "--primary-hover": "#005a9e",
    "--primary-light": "#007acc26",

    # גבולות וצללים
    "--border-color": "#d4d4d4",
    "--shadow-color": "rgba(0, 0, 0, 0.1)",

    # סטטוסים (Level 1)
    "--success": "#388a34",
    "--warning": "#bf8803",
    "--error": "#e51400",
    "--danger-bg": "#e51400",
    "--danger-border": "#c62828",
    "--text-on-warning": "#1a1a1a",

    # קוד
    "--code-bg": "#f3f3f3",
    "--code-text": "#333333",
    "--code-border": "#d4d4d4",

    # UI elements
    "--link-color": "#007acc",
    "--navbar-bg": "#dddddd",
    "--card-bg": "#ffffff",
    "--card-border": "#d4d4d4",
    "--input-bg": "#ffffff",
    "--input-border": "#cecece",

    # כפתורים (Level 2)
    "--btn-primary-bg": "#007acc",
    "--btn-primary-color": "#ffffff",
    "--btn-primary-border": "#007acc",
    "--btn-primary-shadow": "rgba(0, 122, 204, 0.3)",
    "--btn-primary-hover-bg": "#005a9e",
    "--btn-primary-hover-color": "#ffffff",

    # Markdown & Split View — ערך כהה גם בתמה בהירה, ו-``editor.background`` / ``editor.foreground``
    # דורסים אותו (``VSCODE_TO_CSS_MAP``). התצוגה החיה במצב Markdown אינה קוראת אותו: ראו ההערה על
    # ``--split-preview-bg`` ב-``FALLBACK_DARK``.
    "--md-surface": "#1e1e1e",
    "--md-text": "#d4d4d4",

    # Glass (Level 1)
    "--glass": "rgba(0, 0, 0, 0.02)",
    "--glass-border": "rgba(0, 0, 0, 0.05)",
    "--glass-hover": "rgba(0, 0, 0, 0.04)",
    "--glass-blur": "20px",

    # Split View (Level 2 subset for this guide)
    "--split-preview-bg": "#1e1e1e",
    "--split-preview-meta": "#9d9d9d",
    "--split-preview-placeholder": "#6d6d6d",
}


def is_valid_color(value: str) -> bool:
    """בודק אם הערך הוא צבע תקני לפי ה-Regex המגביל (Hex/RGB/RGBA בלבד)."""
    if not value or not isinstance(value, str):
        return False
    return bool(VALID_COLOR_REGEX.match(value.strip()))


def _is_valid_px(value: str) -> bool:
    if not value or not isinstance(value, str):
        return False
    return bool(_VALID_PX_REGEX.match(value.strip().lower()))


def sanitize_css_value(value: str) -> str | None:
    """
    מנקה ומוודא שערך CSS בטוח לשימוש.

    ⚠️ מחזיר None אם הערך לא בטוח!
    """
    if not value or not isinstance(value, str):
        return None

    value = value.strip().lower()

    # חסימת ערכים מסוכנים במפורש
    dangerous_patterns = [
        "url(", "expression(", "javascript:",
        "data:", "behavior:", "binding:",
        "@import", "@charset", "<", ">",
        "/*", "*/", "\\", "\n", "\r",
    ]

    for pattern in dangerous_patterns:
        if pattern in value:
            logger.warning("Blocked dangerous CSS value: %s...", value[:50])
            return None

    # וולידציה כצבע
    if VALID_COLOR_REGEX.match(value):
        return value

    return None


def validate_and_sanitize_theme_variables(variables: dict) -> dict:
    """
    מוודא ומנקה את כל המשתנים בערכה.

    Returns:
        מילון מנוקה עם רק משתנים בטוחים
    """
    sanitized: dict[str, str] = {}

    if not isinstance(variables, dict):
        return sanitized

    for key, value in variables.items():
        if key not in ALLOWED_VARIABLES_WHITELIST:
            logger.warning("Skipped unknown variable: %s", key)
            continue

        # --glass-blur הוא px (לא צבע)
        if key == "--glass-blur":
            if isinstance(value, str) and _is_valid_px(value):
                sanitized[key] = value.strip().lower()
            else:
                logger.warning("Skipped invalid value for %s: %s", key, str(value)[:30])
            continue

        clean_value = sanitize_css_value(value)  # type: ignore[arg-type]
        if clean_value:
            sanitized[key] = clean_value
        else:
            try:
                logger.warning("Skipped invalid value for %s: %s...", key, str(value)[:30])
            except Exception:
                logger.warning("Skipped invalid value for %s", key)

    return sanitized


def strip_jsonc_comments(json_content: str) -> str:
    """
    מסיר הערות JSONC מתוכן JSON.

    VS Code themes עשויים להכיל הערות /* */ או // שלא נתמכות ב-JSON סטנדרטי.
    פונקציה זו מסירה אותן בצורה בטוחה תוך שמירה על strings.

    Args:
        json_content: תוכן JSON/JSONC גולמי

    Returns:
        תוכן JSON ללא הערות
    """
    result = []
    i = 0
    in_string = False
    escape_next = False

    while i < len(json_content):
        char = json_content[i]

        # Handle escape sequences inside strings
        if escape_next:
            result.append(char)
            escape_next = False
            i += 1
            continue

        if in_string:
            result.append(char)
            if char == "\\":
                escape_next = True
            elif char == '"':
                in_string = False
            i += 1
            continue

        # Not in string - check for comments
        if char == '"':
            in_string = True
            result.append(char)
            i += 1
            continue

        # Check for // single-line comment
        if char == "/" and i + 1 < len(json_content) and json_content[i + 1] == "/":
            # Skip until end of line
            while i < len(json_content) and json_content[i] != "\n":
                i += 1
            continue

        # Check for /* multi-line comment */
        if char == "/" and i + 1 < len(json_content) and json_content[i + 1] == "*":
            i += 2  # Skip /*
            # Find closing */
            while i + 1 < len(json_content):
                if json_content[i] == "*" and json_content[i + 1] == "/":
                    i += 2  # Skip */
                    break
                i += 1
            else:
                # Unclosed comment - skip to end
                i = len(json_content)
            continue

        result.append(char)
        i += 1

    return "".join(result)


def _validate_variables_block(variables: object) -> tuple[bool, str]:
    """מוודא בלוק ``variables`` של ערכה — שם המשתנה וערכו.

    מוחזר ``(True, "")`` כשהבלוק תקין, ואחרת ``(False, <הודעה שמציינת את המפתח>)``.
    """
    if not isinstance(variables, dict):
        return False, "'variables' חייב להיות אובייקט"

    for key, value in variables.items():
        if not str(key).startswith("--"):
            return False, f"משתנה CSS חייב להתחיל ב---: {key}"
        if str(key) == "--glass-blur":
            if not _is_valid_px(str(value)):
                return False, f"ערך blur לא תקין: {key}={value}"
        else:
            if not is_valid_color(str(value)):
                return False, f"ערך צבע לא תקין: {key}={value}"

    return True, ""


def validate_theme_json(json_content: str) -> tuple[bool, str]:
    """מוודא שקובץ JSON הוא ערכת נושא תקינה."""
    # הסרת הערות JSONC לפני פרסור (VS Code themes עשויים להכיל /* */ או //)
    cleaned_content = strip_jsonc_comments(json_content)

    try:
        data = json.loads(cleaned_content)
    except json.JSONDecodeError:
        # 🔒 אבטחה: לא מחזירים הודעת חריגה גולמית ללקוח
        logger.exception("Invalid theme JSON content")
        return False, "קובץ JSON לא תקין"

    if not isinstance(data, dict):
        return False, "הקובץ חייב להיות אובייקט JSON"

    # בלוק variables נבדק בשני המסלולים. ערכת VS Code יכולה לשאת אותו כדי לדרוס
    # טוקן שאין לו מקבילה ב-VS Code, וללא הבדיקה הזו ערך פגום בו היה נזרק בשקט
    # אחרי שהמשתמש כבר קיבל "יובאה בהצלחה" — כשל שמדווח כהצלחה.
    if "variables" in data:
        ok, error = _validate_variables_block(data["variables"])
        if not ok:
            return False, error

    # בדיקה אם זו ערכת VS Code
    if "colors" in data:
        if not isinstance(data["colors"], dict):
            return False, "'colors' חייב להיות אובייקט"
        if len(data["colors"]) < 3:
            return False, "ערכת VS Code חייבת להכיל לפחות 3 צבעים"
        return True, ""

    # בדיקה אם זו ערכה בפורמט שלנו
    if "variables" in data:
        return True, ""

    return False, "הקובץ חייב להכיל 'colors' (VS Code) או 'variables' (פורמט מקומי)"


def parse_native_theme(json_content: str | dict) -> dict:
    """
    מפרסר ערכה בפורמט המקומי שלנו.
    """
    if isinstance(json_content, str):
        data = json.loads(json_content)
    else:
        data = json_content

    variables = data.get("variables", {}) if isinstance(data, dict) else {}
    validated_vars = validate_and_sanitize_theme_variables(variables)

    return {
        "name": (data.get("name") if isinstance(data, dict) else None) or "Imported Theme",
        "description": (data.get("description") if isinstance(data, dict) else None) or "",
        "variables": validated_vars,
    }


def parse_vscode_theme(json_content: str | dict) -> dict:
    """
    מפרסר ערכת VS Code ומייצר מילון של CSS Variables.

    Returns:
        מילון עם:
        - name: שם הערכה
        - type: "dark" או "light"
        - variables: CSS Variables
        - syntax_css: CSS להדגשת תחביר (Pygments + CodeMirror fallback)
        - syntax_colors: מילון צבעים לפי tag עבור CodeMirror HighlightStyle דינמי
    """
    if isinstance(json_content, str):
        try:
            # VS Code themes עשויים להיות JSONC (עם // או /* */)
            cleaned = strip_jsonc_comments(json_content)
            theme_data = json.loads(cleaned)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON: {e}")
    else:
        theme_data = json_content

    if not isinstance(theme_data, dict):
        raise ValueError("Theme must be a JSON object")

    colors = theme_data.get("colors", {})
    if not colors:
        raise ValueError("Theme must contain a 'colors' object")

    theme_type = (theme_data.get("type", "dark") or "dark").lower()
    fallback = FALLBACK_DARK if theme_type == "dark" else FALLBACK_LIGHT

    # מיפוי הצבעים
    result = fallback.copy()

    for vscode_key, css_vars in VSCODE_TO_CSS_MAP.items():
        if vscode_key in colors:
            color_value = colors[vscode_key]
            if is_valid_color(str(color_value)):
                if isinstance(css_vars, list):
                    for css_var in css_vars:
                        result[css_var] = str(color_value)
                else:
                    result[css_vars] = str(color_value)
            else:
                logger.warning("Invalid color value for %s: %s", vscode_key, str(color_value))

    result = _compute_derived_colors(result)

    # 🎨 יצירת CSS להדגשת תחביר מ-tokenColors
    syntax_css_parts = []
    syntax_colors: dict[str, dict] = {}
    token_colors = theme_data.get("tokenColors", [])

    if token_colors:
        # 🆕 מילון צבעים לפי tag (עבור HighlightStyle דינמי)
        syntax_colors = generate_syntax_colors_from_tokens(token_colors)

        # CodeMirror CSS (.tok-* classes) - fallback
        cm_css = generate_codemirror_css_from_tokens(token_colors)
        cm_css = sanitize_codemirror_css(cm_css)
        if cm_css:
            syntax_css_parts.append("/* CodeMirror syntax highlighting */")
            syntax_css_parts.append(cm_css)

        # Pygments CSS (.source .k, .source .c, etc.)
        py_css = generate_pygments_css_from_tokens(token_colors)
        if py_css:
            syntax_css_parts.append("\n/* Pygments syntax highlighting */")
            syntax_css_parts.append(py_css)

        # 🆕 Highlight.js CSS (.hljs-* classes) - for Markdown Preview
        # מעבירים את צבעי ברירת המחדל לטקסט שלא מסומן (משתנים, קבועים וכו')
        editor_fg = colors.get("editor.foreground")
        editor_bg = colors.get("editor.background")
        hljs_css = generate_hljs_css_from_tokens(token_colors, editor_fg, editor_bg)
        if hljs_css:
            syntax_css_parts.append("\n/* Highlight.js syntax highlighting (Preview) */")
            syntax_css_parts.append(hljs_css)

    syntax_css = "\n".join(syntax_css_parts)

    return {
        "name": theme_data.get("name", "Imported Theme"),
        "type": theme_type,
        "variables": result,
        "syntax_css": syntax_css,
        "syntax_colors": syntax_colors,  # 🆕 לשימוש ב-HighlightStyle דינמי
    }


def _compute_derived_colors(variables: dict) -> dict:
    """
    מחשב צבעים נגזרים שלא קיימים ישירות ב-VS Code.
    """
    result = variables.copy()

    # primary-light מבוסס על primary
    if "--primary" in result and "--primary-light" not in result:
        primary = result["--primary"]
        result["--primary-light"] = color_with_opacity(primary, 0.15)

    # shadow-color מבוסס על סוג הערכה
    if "--shadow-color" not in result:
        bg = result.get("--bg-primary", "#000")
        if _is_dark_color(str(bg)):
            result["--shadow-color"] = "rgba(0, 0, 0, 0.4)"
        else:
            result["--shadow-color"] = "rgba(0, 0, 0, 0.1)"

    # גזירת טוקני כפתורים למניעת אי-תאימות ויזואלית
    if "--btn-primary-bg" in result and "--btn-primary-border" not in result:
        result["--btn-primary-border"] = result["--btn-primary-bg"]

    if "--btn-primary-hover-bg" in result and "--btn-primary-hover-color" not in result:
        result["--btn-primary-hover-color"] = result.get("--btn-primary-color", "#ffffff")

    if "--btn-primary-bg" in result and "--btn-primary-shadow" not in result:
        result["--btn-primary-shadow"] = color_with_opacity(result["--btn-primary-bg"], 0.3)

    return result


# ==========================================
# פונקציות עזר למניפולציית צבעים בטוחה
# ==========================================

def normalize_color_to_rgba(color: str) -> tuple[int, int, int, float] | None:
    """
    ממיר כל פורמט צבע תקני ל-tuple של (R, G, B, A).

    תומך ב:
    - Hex מקוצר: #fff
    - Hex מלא: #ffffff
    - Hex עם alpha: #ffffffff
    - RGB: rgb(255, 255, 255)
    - RGBA: rgba(255, 255, 255, 0.5)
    """
    if not color or not isinstance(color, str):
        return None

    color = color.strip().lower()

    # Hex format
    if color.startswith("#"):
        hex_val = color[1:]

        if len(hex_val) == 3:
            r = int(hex_val[0] * 2, 16)
            g = int(hex_val[1] * 2, 16)
            b = int(hex_val[2] * 2, 16)
            return (r, g, b, 1.0)
        if len(hex_val) == 4:
            r = int(hex_val[0] * 2, 16)
            g = int(hex_val[1] * 2, 16)
            b = int(hex_val[2] * 2, 16)
            a = int(hex_val[3] * 2, 16) / 255
            return (r, g, b, a)
        if len(hex_val) == 6:
            try:
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
                return (r, g, b, 1.0)
            except ValueError:
                return None
        if len(hex_val) == 8:
            try:
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
                a = int(hex_val[6:8], 16) / 255
                return (r, g, b, a)
            except ValueError:
                return None
        return None

    # RGB format
    rgb_match = re.match(
        rf"^rgb\(\s*({_RGB_COMPONENT_REGEX})\s*,\s*({_RGB_COMPONENT_REGEX})\s*,\s*({_RGB_COMPONENT_REGEX})\s*\)$",
        color,
    )
    if rgb_match:
        r, g, b = map(int, rgb_match.groups())
        if all(0 <= c <= 255 for c in (r, g, b)):
            return (r, g, b, 1.0)
        return None

    # RGBA format
    rgba_match = re.match(
        rf"^rgba\(\s*({_RGB_COMPONENT_REGEX})\s*,\s*({_RGB_COMPONENT_REGEX})\s*,\s*({_RGB_COMPONENT_REGEX})\s*,\s*({_RGBA_ALPHA_REGEX})\s*\)$",
        color,
    )
    if rgba_match:
        r, g, b = map(int, rgba_match.groups()[:3])
        try:
            a = float(rgba_match.group(4))
        except ValueError:
            return None
        if all(0 <= c <= 255 for c in (r, g, b)) and 0.0 <= a <= 1.0:
            return (r, g, b, a)
        return None

    return None


def rgba_to_css(r: int, g: int, b: int, a: float) -> str:
    """ממיר RGBA tuple למחרוזת CSS."""
    if a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r}, {g}, {b}, {a:.2f})"


def color_with_opacity(color: str, opacity: float) -> str:
    """
    מחזיר צבע עם שקיפות חדשה.
    """
    rgba = normalize_color_to_rgba(color)
    if rgba is None:
        return "rgba(128, 128, 128, 0.15)"
    r, g, b, _ = rgba
    return rgba_to_css(r, g, b, opacity)


def lighten_color(color: str, amount: float = 0.2) -> str:
    rgba = normalize_color_to_rgba(color)
    if rgba is None:
        return color
    r, g, b, a = rgba
    r = min(255, int(r + (255 - r) * amount))
    g = min(255, int(g + (255 - g) * amount))
    b = min(255, int(b + (255 - b) * amount))
    return rgba_to_css(r, g, b, a)


def darken_color(color: str, amount: float = 0.2) -> str:
    rgba = normalize_color_to_rgba(color)
    if rgba is None:
        return color
    r, g, b, a = rgba
    r = max(0, int(r * (1 - amount)))
    g = max(0, int(g * (1 - amount)))
    b = max(0, int(b * (1 - amount)))
    return rgba_to_css(r, g, b, a)


def _is_dark_color(hex_color: str) -> bool:
    """בודק אם צבע hex הוא כהה (luminance נמוך)."""
    if not isinstance(hex_color, str) or not hex_color.startswith("#"):
        return True

    hex_val = hex_color.lstrip("#")
    if len(hex_val) == 3:
        hex_val = "".join(c * 2 for c in hex_val)
    if len(hex_val) not in (6, 8):
        return True

    try:
        r = int(hex_val[0:2], 16)
        g = int(hex_val[2:4], 16)
        b = int(hex_val[4:6], 16)
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return luminance < 0.5
    except Exception:
        return True


# ==========================================
# Syntax Highlighting: tokenColors → CodeMirror
# ==========================================

# ==========================================
# 🎨 CodeMirror 6 Tags Mapping (for HighlightStyle.define)
# ==========================================
# המיפוי הזה ממיר VS Code TextMate scopes לשמות של CodeMirror tags.
# ה-tags משמשים ליצירת HighlightStyle דינמי ב-JavaScript.
#
# ⚠️ חשוב: שמות ה-tags חייבים להתאים לשמות ב-@lezer/highlight
# ראה: https://lezer.codemirror.net/docs/ref/#highlight.tags
# ==========================================

# מיפוי VS Code scopes → CodeMirror tag names (לא classes!)
# זה מאפשר יצירת HighlightStyle דינמי עם צבעים ייחודיים לכל סוג
VSCODE_TO_CM_TAG: dict[str, str] = {
    # ===========================================
    # Comments - מיפוי פשוט
    # ===========================================
    "comment": "comment",
    "comment.line": "lineComment",
    "comment.block": "blockComment",
    "comment.block.documentation": "docComment",
    "punctuation.definition.comment": "comment",

    # ===========================================
    # Strings
    # ===========================================
    "string": "string",
    "string.quoted": "string",
    "string.quoted.single": "string",
    "string.quoted.double": "string",
    "string.quoted.triple": "string",
    "string.template": "special(string)",
    "string.regexp": "regexp",
    "string.interpolated": "special(string)",

    # ===========================================
    # Keywords
    # ===========================================
    "keyword": "keyword",
    "keyword.control": "controlKeyword",
    "keyword.control.flow": "controlKeyword",
    "keyword.control.import": "moduleKeyword",
    "keyword.control.export": "moduleKeyword",
    "keyword.control.conditional": "controlKeyword",
    "keyword.control.loop": "controlKeyword",
    "keyword.control.return": "controlKeyword",
    "keyword.control.trycatch": "controlKeyword",
    "keyword.other": "keyword",
    "keyword.other.unit": "unit",

    # ===========================================
    # Storage (def, class, var, let, const)
    # ===========================================
    "storage": "definitionKeyword",
    "storage.type": "definitionKeyword",
    "storage.type.function": "definitionKeyword",
    "storage.type.class": "definitionKeyword",
    "storage.modifier": "modifier",
    "storage.modifier.async": "modifier",

    # ===========================================
    # Functions - הבחנה בין הגדרה לקריאה!
    # ===========================================
    # 🔑 CodeMirror Python parser משתמש ב-function(definition(...)) לא definition(function(...))!
    # ראה: ``FunctionDefinition/VariableName`` ב-``styleTags`` של ``@lezer/python``
    "entity.name.function": "function(definition(variableName))",
    "entity.name.function.method": "function(definition(variableName))",
    "entity.name.function.decorator": "macroName",
    "meta.function.decorator": "macroName",
    # קריאות לפונקציות
    "meta.function-call": "function(variableName)",
    "meta.function-call.generic": "function(variableName)",
    "entity.name.function.call": "function(variableName)",
    # פונקציות מובנות
    "support.function": "standard(function(variableName))",
    "support.function.builtin": "standard(function(variableName))",
    "support.function.magic": "special(function(variableName))",

    # ===========================================
    # Variables - הבחנה בין סוגים שונים
    # ===========================================
    "variable": "variableName",
    "variable.parameter": "local(variableName)",
    "variable.parameter.function": "local(variableName)",
    "variable.other": "variableName",
    "variable.other.readwrite": "variableName",
    "variable.other.constant": "constant(variableName)",
    "variable.other.enummember": "constant(variableName)",
    "variable.language": "self",
    "variable.language.this": "self",
    "variable.language.self": "self",
    "variable.language.super": "self",

    # ===========================================
    # Constants & Numbers
    # ===========================================
    "constant": "atom",
    "constant.numeric": "number",
    "constant.numeric.integer": "integer",
    "constant.numeric.float": "float",
    "constant.numeric.hex": "integer",
    "constant.numeric.binary": "integer",
    "constant.numeric.octal": "integer",
    "constant.language": "atom",
    "constant.language.boolean": "bool",
    "constant.language.boolean.true": "bool",
    "constant.language.boolean.false": "bool",
    "constant.language.null": "null",
    "constant.language.undefined": "null",
    "constant.character": "character",
    "constant.character.escape": "escape",
    "constant.other": "atom",

    # ===========================================
    # Types & Classes
    # ===========================================
    "entity.name.type": "typeName",
    "entity.name.type.class": "className",
    "entity.name.type.interface": "typeName",
    "entity.name.type.enum": "typeName",
    "entity.name.type.module": "namespace",
    "entity.name.type.namespace": "namespace",
    "entity.name.class": "definition(className)",
    "entity.name.namespace": "namespace",
    "entity.name.module": "namespace",
    "support.type": "standard(typeName)",
    "support.type.primitive": "typeName",
    "support.class": "standard(className)",
    "support.class.builtin": "standard(className)",

    # ===========================================
    # Operators
    # ===========================================
    "keyword.operator": "operator",
    "keyword.operator.assignment": "definitionOperator",
    "keyword.operator.comparison": "compareOperator",
    "keyword.operator.logical": "logicOperator",
    "keyword.operator.arithmetic": "arithmeticOperator",
    "keyword.operator.bitwise": "bitwiseOperator",
    "keyword.operator.ternary": "operator",
    "keyword.operator.spread": "operator",
    "keyword.operator.new": "operatorKeyword",
    "keyword.operator.expression": "operatorKeyword",
    "keyword.operator.typeof": "operatorKeyword",
    "keyword.operator.instanceof": "operatorKeyword",

    # ===========================================
    # Properties & Attributes
    # ===========================================
    "entity.other.attribute-name": "attributeName",
    "entity.other.attribute-name.class": "attributeName",
    "entity.other.attribute-name.id": "attributeName",
    "support.type.property-name": "propertyName",
    "support.type.property-name.json": "propertyName",
    "meta.object-literal.key": "propertyName",
    "variable.other.property": "propertyName",
    "variable.other.object.property": "propertyName",
    "meta.attribute": "attributeName",

    # ===========================================
    # Tags (HTML/XML/JSX)
    # ===========================================
    "entity.name.tag": "tagName",
    "entity.name.tag.html": "tagName",
    "entity.name.tag.xml": "tagName",
    "entity.name.tag.css": "tagName",
    "punctuation.definition.tag": "angleBracket",
    "punctuation.definition.tag.begin": "angleBracket",
    "punctuation.definition.tag.end": "angleBracket",
    "support.class.component": "className",
    "support.class.component.jsx": "className",

    # ===========================================
    # Punctuation
    # ===========================================
    "punctuation": "punctuation",
    "punctuation.definition.string": "string",
    "punctuation.definition.string.begin": "string",
    "punctuation.definition.string.end": "string",
    "punctuation.separator": "separator",
    "punctuation.terminator": "punctuation",
    "punctuation.accessor": "punctuation",
    "punctuation.bracket": "bracket",
    "punctuation.section": "punctuation",
    "meta.brace": "brace",
    "meta.brace.round": "paren",
    "meta.brace.square": "squareBracket",
    "meta.brace.curly": "brace",

    # ===========================================
    # Errors & Special
    # ===========================================
    "invalid": "invalid",
    "invalid.illegal": "invalid",
    "invalid.deprecated": "invalid",

    # ===========================================
    # Markup (Markdown)
    # ===========================================
    "markup.heading": "heading",
    "markup.heading.1": "heading1",
    "markup.heading.2": "heading2",
    "markup.heading.setext": "heading",
    "markup.bold": "strong",
    "markup.italic": "emphasis",
    "markup.underline": "link",
    "markup.underline.link": "link",
    "markup.inserted": "inserted",
    "markup.deleted": "deleted",
    "markup.changed": "changed",
    "markup.quote": "quote",
    "markup.list": "list",
    "markup.raw": "monospace",
    "markup.inline.raw": "monospace",

    # ===========================================
    # Git Diff
    # ===========================================
    "meta.diff.header": "meta",
    "markup.inserted.diff": "inserted",
    "markup.deleted.diff": "deleted",

    # ===========================================
    # Labels & Special Names
    # ===========================================
    "entity.name.label": "labelName",
    "entity.name.section": "heading",

    # ===========================================
    # Additional
    # ===========================================
    "meta": "meta",
    "meta.embedded": "meta",
    "meta.preprocessor": "processingInstruction",
    "emphasis": "emphasis",
    "strong": "strong",
    "link": "link",
    "url": "url",
    "source": "content",
}


# ==========================================
# 🎨 Legacy: CodeMirror 6 CSS Classes Mapping (for classHighlighter)
# ==========================================
# שמור לתאימות לאחור עם classHighlighter
# ==========================================

TOKEN_TO_CODEMIRROR_MAP: dict[str, str] = {
    # ===========================================
    # Comments
    # ===========================================
    "comment": ".tok-comment",
    "comment.line": ".tok-comment",
    "comment.block": ".tok-comment",
    "comment.block.documentation": ".tok-comment",
    "punctuation.definition.comment": ".tok-comment",

    # ===========================================
    # Strings
    # ===========================================
    "string": ".tok-string",
    "string.quoted": ".tok-string",
    "string.quoted.single": ".tok-string",
    "string.quoted.double": ".tok-string",
    "string.quoted.triple": ".tok-string",
    "string.template": ".tok-string2",
    "string.regexp": ".tok-string2",
    "string.interpolated": ".tok-string2",

    # ===========================================
    # Keywords (מילות מפתח של השפה)
    # ===========================================
    "keyword": ".tok-keyword",
    "keyword.control": ".tok-keyword",
    "keyword.control.flow": ".tok-keyword",
    "keyword.control.import": ".tok-keyword",
    "keyword.control.export": ".tok-keyword",
    "keyword.control.conditional": ".tok-keyword",
    "keyword.control.loop": ".tok-keyword",
    "keyword.control.return": ".tok-keyword",
    "keyword.control.trycatch": ".tok-keyword",
    "keyword.other": ".tok-keyword",
    "keyword.other.unit": ".tok-keyword",

    # ===========================================
    # Storage (הגדרות משתנים/פונקציות)
    # ===========================================
    "storage": ".tok-keyword",
    "storage.type": ".tok-keyword",
    "storage.type.function": ".tok-keyword",
    "storage.type.class": ".tok-keyword",
    "storage.modifier": ".tok-keyword",
    "storage.modifier.async": ".tok-keyword",

    # ===========================================
    # Functions (פונקציות והגדרותיהן)
    # ===========================================
    # הגדרות פונקציות משתמשות ב-definition class
    "entity.name.function": ".tok-variableName.tok-definition",
    "entity.name.function.method": ".tok-variableName.tok-definition",
    "entity.name.function.decorator": ".tok-macroName",
    # קריאות לפונקציות (ללא definition)
    "meta.function-call": ".tok-variableName",
    "meta.function-call.generic": ".tok-variableName",
    "entity.name.function.call": ".tok-variableName",
    "entity.name.function.method.call": ".tok-variableName",
    # Built-in functions
    "support.function": ".tok-variableName",
    "support.function.builtin": ".tok-variableName",
    "support.function.magic": ".tok-variableName",

    # ===========================================
    # Variables (משתנים)
    # ===========================================
    "variable": ".tok-variableName",
    "variable.parameter": ".tok-variableName.tok-local",
    "variable.parameter.function": ".tok-variableName.tok-local",
    "variable.other": ".tok-variableName",
    "variable.other.readwrite": ".tok-variableName",
    "variable.other.constant": ".tok-variableName2",
    "variable.other.enummember": ".tok-variableName2",
    "variable.language": ".tok-variableName2",
    "variable.language.this": ".tok-variableName2",
    "variable.language.self": ".tok-variableName2",
    "variable.language.super": ".tok-variableName2",

    # ===========================================
    # Constants (קבועים ומספרים)
    # ===========================================
    "constant": ".tok-atom",
    "constant.numeric": ".tok-number",
    "constant.numeric.integer": ".tok-number",
    "constant.numeric.float": ".tok-number",
    "constant.numeric.hex": ".tok-number",
    "constant.numeric.binary": ".tok-number",
    "constant.numeric.octal": ".tok-number",
    "constant.language": ".tok-atom",
    "constant.language.boolean": ".tok-bool",
    "constant.language.boolean.true": ".tok-bool",
    "constant.language.boolean.false": ".tok-bool",
    "constant.language.null": ".tok-atom",
    "constant.language.undefined": ".tok-atom",
    "constant.character": ".tok-string",
    "constant.character.escape": ".tok-string2",
    "constant.other": ".tok-atom",

    # ===========================================
    # Types & Classes (טיפוסים ומחלקות)
    # ===========================================
    "entity.name.type": ".tok-typeName",
    "entity.name.type.class": ".tok-className",
    "entity.name.type.interface": ".tok-typeName",
    "entity.name.type.enum": ".tok-typeName",
    "entity.name.type.module": ".tok-namespace",
    "entity.name.type.namespace": ".tok-namespace",
    "entity.name.class": ".tok-className",
    "entity.name.namespace": ".tok-namespace",
    "entity.name.module": ".tok-namespace",
    "support.type": ".tok-typeName",
    "support.type.primitive": ".tok-typeName",
    "support.class": ".tok-className",
    "support.class.builtin": ".tok-className",

    # ===========================================
    # Operators (אופרטורים)
    # ===========================================
    "keyword.operator": ".tok-operator",
    "keyword.operator.assignment": ".tok-operator",
    "keyword.operator.comparison": ".tok-operator",
    "keyword.operator.logical": ".tok-operator",
    "keyword.operator.arithmetic": ".tok-operator",
    "keyword.operator.bitwise": ".tok-operator",
    "keyword.operator.ternary": ".tok-operator",
    "keyword.operator.spread": ".tok-operator",
    "keyword.operator.new": ".tok-keyword",
    "keyword.operator.expression": ".tok-keyword",
    "keyword.operator.typeof": ".tok-keyword",
    "keyword.operator.instanceof": ".tok-keyword",

    # ===========================================
    # Properties & Attributes
    # ===========================================
    "entity.other.attribute-name": ".tok-propertyName",
    "entity.other.attribute-name.class": ".tok-propertyName",
    "entity.other.attribute-name.id": ".tok-propertyName",
    "support.type.property-name": ".tok-propertyName",
    "support.type.property-name.json": ".tok-propertyName",
    "meta.object-literal.key": ".tok-propertyName",
    "variable.other.property": ".tok-propertyName",
    "variable.other.object.property": ".tok-propertyName",

    # ===========================================
    # Tags (HTML/XML/JSX)
    # ===========================================
    "entity.name.tag": ".tok-tagName",
    "entity.name.tag.html": ".tok-tagName",
    "entity.name.tag.xml": ".tok-tagName",
    "entity.name.tag.css": ".tok-tagName",
    "punctuation.definition.tag": ".tok-punctuation",
    "punctuation.definition.tag.begin": ".tok-punctuation",
    "punctuation.definition.tag.end": ".tok-punctuation",
    "support.class.component": ".tok-className",
    "support.class.component.jsx": ".tok-className",

    # ===========================================
    # Punctuation (סימני פיסוק)
    # ===========================================
    "punctuation": ".tok-punctuation",
    "punctuation.definition.string": ".tok-string",
    "punctuation.definition.string.begin": ".tok-string",
    "punctuation.definition.string.end": ".tok-string",
    "punctuation.separator": ".tok-punctuation",
    "punctuation.terminator": ".tok-punctuation",
    "punctuation.accessor": ".tok-punctuation",
    "punctuation.bracket": ".tok-punctuation",
    "punctuation.section": ".tok-punctuation",
    "meta.brace": ".tok-punctuation",
    "meta.brace.round": ".tok-punctuation",
    "meta.brace.square": ".tok-punctuation",
    "meta.brace.curly": ".tok-punctuation",

    # ===========================================
    # Errors & Special
    # ===========================================
    "invalid": ".tok-invalid",
    "invalid.illegal": ".tok-invalid",
    "invalid.deprecated": ".tok-invalid",

    # ===========================================
    # Markup (Markdown/HTML content)
    # ===========================================
    "markup.heading": ".tok-heading",
    "markup.heading.1": ".tok-heading",
    "markup.heading.2": ".tok-heading",
    "markup.heading.setext": ".tok-heading",
    "markup.bold": ".tok-strong",
    "markup.italic": ".tok-emphasis",
    "markup.underline": ".tok-link",
    "markup.underline.link": ".tok-link",
    "markup.inserted": ".tok-inserted",
    "markup.deleted": ".tok-deleted",
    "markup.changed": ".tok-atom",
    "markup.quote": ".tok-meta",
    "markup.list": ".tok-punctuation",
    "markup.raw": ".tok-string",
    "markup.inline.raw": ".tok-string",

    # ===========================================
    # Git Diff
    # ===========================================
    "meta.diff.header": ".tok-meta",
    "markup.inserted.diff": ".tok-inserted",
    "markup.deleted.diff": ".tok-deleted",

    # ===========================================
    # Labels & Special Names
    # ===========================================
    "entity.name.label": ".tok-labelName",
    "entity.name.section": ".tok-heading",

    # ===========================================
    # Additional CodeMirror 6 Classes
    # ===========================================
    "meta": ".tok-meta",
    "meta.embedded": ".tok-meta",
    "meta.preprocessor": ".tok-meta",
    "emphasis": ".tok-emphasis",
    "strong": ".tok-strong",
    "link": ".tok-link",
    "url": ".tok-url",
    "source": ".tok-meta",
}

# ==========================================
# 🎨 Pygments Token Classes Mapping
# ==========================================
# מיפוי VS Code TextMate scopes ל-Pygments CSS classes
# ראה: https://pygments.org/docs/tokens/
# ==========================================

# ==========================================
# 🎨 Highlight.js Classes Mapping
# ==========================================
# מיפוי VS Code TextMate scopes ל-highlight.js CSS classes
# ראה: https://highlightjs.readthedocs.io/en/latest/css-classes-reference.html
# ==========================================

TOKEN_TO_HLJS_MAP: dict[str, str] = {
    # ===========================================
    # Comments
    # ===========================================
    "comment": ".hljs-comment",
    "comment.line": ".hljs-comment",
    "comment.block": ".hljs-comment",
    "comment.block.documentation": ".hljs-doctag",
    "punctuation.definition.comment": ".hljs-comment",

    # ===========================================
    # Strings
    # ===========================================
    "string": ".hljs-string",
    "string.quoted": ".hljs-string",
    "string.quoted.single": ".hljs-string",
    "string.quoted.double": ".hljs-string",
    "string.quoted.triple": ".hljs-string",
    "string.template": ".hljs-string",
    "string.regexp": ".hljs-regexp",
    "string.interpolated": ".hljs-string",
    "string.other": ".hljs-string",

    # ===========================================
    # Keywords
    # ===========================================
    "keyword": ".hljs-keyword",
    "keyword.control": ".hljs-keyword",
    "keyword.control.flow": ".hljs-keyword",
    "keyword.control.import": ".hljs-keyword",
    "keyword.control.export": ".hljs-keyword",
    "keyword.control.conditional": ".hljs-keyword",
    "keyword.control.loop": ".hljs-keyword",
    "keyword.control.return": ".hljs-keyword",
    "keyword.control.trycatch": ".hljs-keyword",
    "keyword.other": ".hljs-keyword",
    "keyword.other.unit": ".hljs-number",
    "keyword.operator": ".hljs-operator",

    # ===========================================
    # Storage (types and modifiers)
    # ===========================================
    "storage": ".hljs-keyword",
    "storage.type": ".hljs-type",
    "storage.type.function": ".hljs-keyword",
    "storage.type.class": ".hljs-keyword",
    "storage.modifier": ".hljs-keyword",
    "storage.modifier.async": ".hljs-keyword",

    # ===========================================
    # Constants (numbers, booleans, etc.)
    # ===========================================
    "constant": ".hljs-literal",
    "constant.numeric": ".hljs-number",
    "constant.numeric.integer": ".hljs-number",
    "constant.numeric.float": ".hljs-number",
    "constant.numeric.hex": ".hljs-number",
    "constant.numeric.octal": ".hljs-number",
    "constant.numeric.binary": ".hljs-number",
    "constant.language": ".hljs-literal",
    "constant.language.boolean": ".hljs-literal",
    "constant.language.boolean.true": ".hljs-literal",
    "constant.language.boolean.false": ".hljs-literal",
    "constant.language.null": ".hljs-literal",
    "constant.language.undefined": ".hljs-literal",
    "constant.character": ".hljs-string",
    "constant.character.escape": ".hljs-char.escape_",
    "constant.other": ".hljs-literal",

    # ===========================================
    # Functions
    # ===========================================
    "entity.name.function": ".hljs-title.function_",
    "entity.name.function.method": ".hljs-title.function_",
    "entity.name.function.decorator": ".hljs-meta",
    "support.function": ".hljs-built_in",
    "support.function.builtin": ".hljs-built_in",
    "meta.function-call": ".hljs-title.function_",

    # ===========================================
    # Classes and Types
    # ===========================================
    "entity.name.class": ".hljs-title.class_",
    "entity.name.type": ".hljs-type",
    "entity.name.type.class": ".hljs-title.class_",
    "support.class": ".hljs-built_in",
    "support.type": ".hljs-type",
    "entity.other.inherited-class": ".hljs-title.class_.inherited__",

    # ===========================================
    # Variables
    # ===========================================
    "variable": ".hljs-variable",
    "variable.other": ".hljs-variable",
    "variable.parameter": ".hljs-params",
    "variable.language": ".hljs-variable.language_",
    "variable.language.this": ".hljs-variable.language_",
    "variable.language.self": ".hljs-variable.language_",

    # ===========================================
    # HTML/XML Tags and Attributes
    # ===========================================
    "entity.name.tag": ".hljs-name",
    "entity.other.attribute-name": ".hljs-attr",
    "punctuation.definition.tag": ".hljs-tag",

    # ===========================================
    # Operators and Punctuation
    # ===========================================
    "punctuation": ".hljs-punctuation",
    "punctuation.separator": ".hljs-punctuation",
    "punctuation.definition.string": ".hljs-string",

    # ===========================================
    # Markdown
    # ===========================================
    "entity.name.section.markdown": ".hljs-section",
    "markup.heading": ".hljs-section",
    "markup.bold": ".hljs-strong",
    "markup.italic": ".hljs-emphasis",
    "markup.raw": ".hljs-code",
    "markup.inline.raw": ".hljs-code",
    "markup.deleted": ".hljs-deletion",
    "markup.inserted": ".hljs-addition",
    "markup.list": ".hljs-bullet",

    # ===========================================
    # Meta
    # ===========================================
    "meta": ".hljs-meta",
    "meta.preprocessor": ".hljs-meta",
    "meta.decorator": ".hljs-meta",

    # ===========================================
    # Invalid/Error
    # ===========================================
    "invalid": ".hljs-comment",  # no error class in hljs, fallback to comment
    "invalid.deprecated": ".hljs-comment",

    # ===========================================
    # Links & URLs
    # ===========================================
    "markup.underline.link": ".hljs-link",
    "string.other.link": ".hljs-link",

    # ===========================================
    # Quote
    # ===========================================
    "markup.quote": ".hljs-quote",

    # ===========================================
    # Symbols
    # ===========================================
    "constant.other.symbol": ".hljs-symbol",
    "entity.name.label": ".hljs-symbol",
}


TOKEN_TO_PYGMENTS_MAP: dict[str, str] = {
    # ===========================================
    # Comments
    # ===========================================
    "comment": ".c",
    "comment.line": ".c1",
    "comment.block": ".cm",
    "comment.block.documentation": ".cm",
    "punctuation.definition.comment": ".c",

    # ===========================================
    # Strings
    # ===========================================
    "string": ".s",
    "string.quoted": ".s",
    "string.quoted.single": ".s1",
    "string.quoted.double": ".s2",
    "string.quoted.triple": ".s",
    "string.template": ".s",
    "string.regexp": ".sr",
    "string.interpolated": ".si",
    "string.other": ".s",

    # ===========================================
    # Keywords
    # ===========================================
    "keyword": ".k",
    "keyword.control": ".k",
    "keyword.control.flow": ".k",
    "keyword.control.import": ".kn",
    "keyword.control.export": ".kn",
    "keyword.control.conditional": ".k",
    "keyword.control.loop": ".k",
    "keyword.control.return": ".k",
    "keyword.control.trycatch": ".k",
    "keyword.other": ".k",
    "keyword.other.unit": ".k",
    "keyword.operator": ".o",

    # ===========================================
    # Storage (types and modifiers)
    # ===========================================
    "storage": ".k",
    "storage.type": ".kt",
    "storage.type.function": ".kd",
    "storage.type.class": ".kd",
    "storage.modifier": ".kd",
    "storage.modifier.async": ".k",

    # ===========================================
    # Constants (numbers, booleans, etc.)
    # ===========================================
    "constant": ".kc",
    "constant.numeric": ".m",
    "constant.numeric.integer": ".mi",
    "constant.numeric.float": ".mf",
    "constant.numeric.hex": ".mh",
    "constant.numeric.octal": ".mo",
    "constant.numeric.binary": ".mb",
    "constant.language": ".kc",  # true, false, null
    "constant.character": ".sc",
    "constant.character.escape": ".se",
    "constant.other": ".kc",

    # ===========================================
    # Functions
    # ===========================================
    "entity.name.function": ".nf",
    "entity.name.function.method": ".nf",
    "entity.name.function.decorator": ".nd",
    "support.function": ".nf",
    "meta.function-call": ".nf",

    # ===========================================
    # Classes and Types
    # ===========================================
    "entity.name.class": ".nc",
    "entity.name.type": ".nc",
    "entity.name.type.class": ".nc",
    "support.class": ".nc",
    "support.type": ".kt",
    "entity.other.inherited-class": ".nc",

    # ===========================================
    # Variables
    # ===========================================
    "variable": ".n",
    "variable.other": ".n",
    "variable.parameter": ".n",
    "variable.language": ".nb",  # self, this
    "variable.function": ".nf",

    # ===========================================
    # HTML/XML Tags and Attributes
    # ===========================================
    "entity.name.tag": ".nt",
    "entity.other.attribute-name": ".na",
    "punctuation.definition.tag": ".p",

    # ===========================================
    # Operators and Punctuation
    # ===========================================
    "punctuation": ".p",
    "punctuation.separator": ".p",
    "punctuation.definition.string": ".p",

    # ===========================================
    # Markdown
    # ===========================================
    "entity.name.section.markdown": ".gh",  # Generic.Heading
    "markup.heading": ".gh",
    "markup.bold": ".gs",
    "markup.italic": ".ge",
    "markup.raw": ".s",  # code block
    "markup.inline.raw": ".s",
    "markup.deleted": ".gd",
    "markup.inserted": ".gi",
    "markup.changed": ".go",

    # ===========================================
    # Invalid/Error
    # ===========================================
    "invalid": ".err",
    "invalid.deprecated": ".err",
}


# ==========================================
# 🎨 Dynamic Syntax Colors (for HighlightStyle.define)
# ==========================================


def _find_cm_tag(scope: str) -> str | None:
    """
    מוצא את ה-CodeMirror tag המתאים ל-scope.

    Args:
        scope: VS Code TextMate scope (e.g., "keyword.control.import")

    Returns:
        CodeMirror tag name (e.g., "moduleKeyword") או None אם אין התאמה
    """
    if not scope or not isinstance(scope, str):
        return None

    # התאמה מדויקת
    if scope in VSCODE_TO_CM_TAG:
        return VSCODE_TO_CM_TAG[scope]

    # חיפוש ההתאמה הספציפית ביותר
    best_match: str | None = None
    best_match_length = 0

    for vs_scope, cm_tag in VSCODE_TO_CM_TAG.items():
        if scope.startswith(vs_scope + ".") or scope == vs_scope:
            if len(vs_scope) > best_match_length:
                best_match = cm_tag
                best_match_length = len(vs_scope)
        elif vs_scope.startswith(scope + ".") or vs_scope == scope:
            if len(scope) > best_match_length:
                best_match = cm_tag
                best_match_length = len(scope)

    return best_match


def generate_syntax_colors_from_tokens(token_colors: list[dict]) -> dict[str, dict]:
    """
    ממיר tokenColors של VS Code למילון צבעים עבור CodeMirror HighlightStyle.

    🎨 זה מאפשר צביעה עשירה יותר מאשר classHighlighter בלבד,
    כי כל tag מקבל צבע ייחודי (לא רק classes משותפים).

    Args:
        token_colors: רשימת tokenColors מקובץ VS Code theme

    Returns:
        מילון בפורמט: {
            "keyword": {"color": "#ff0000"},
            "controlKeyword": {"color": "#00ff00", "fontStyle": "bold"},
            ...
        }
    """
    if not isinstance(token_colors, list):
        return {}

    # מילון צבעים לפי tag
    colors_by_tag: dict[str, dict] = {}

    for token in token_colors:
        if not isinstance(token, dict):
            continue

        scopes = token.get("scope", [])
        if isinstance(scopes, str):
            scopes = [scopes]
        if not isinstance(scopes, list):
            continue

        settings = token.get("settings", {})
        if not isinstance(settings, dict):
            continue

        foreground = settings.get("foreground")
        font_style = settings.get("fontStyle", "") or ""

        if not foreground or not is_valid_color(str(foreground)):
            continue

        for scope in scopes:
            cm_tag = _find_cm_tag(str(scope))
            if not cm_tag:
                continue

            # 🔑 אם כבר יש צבע לזה, נדלג (הראשון מנצח - בד"כ הספציפי יותר)
            if cm_tag in colors_by_tag:
                continue

            style: dict[str, str] = {"color": str(foreground).strip()}

            fs = str(font_style).lower()
            if "italic" in fs:
                style["fontStyle"] = "italic"
            if "bold" in fs:
                style["fontWeight"] = "bold"

            colors_by_tag[cm_tag] = style

    return colors_by_tag


def _find_hljs_class(scope: str) -> str | None:
    """
    מוצא את ה-highlight.js class המתאים ל-scope.

    Args:
        scope: VS Code TextMate scope (e.g., "keyword.control.import")

    Returns:
        highlight.js CSS class (e.g., ".hljs-keyword") או None אם אין התאמה
    """
    if not scope or not isinstance(scope, str):
        return None

    # התאמה מדויקת - עדיפות ראשונה
    if scope in TOKEN_TO_HLJS_MAP:
        return TOKEN_TO_HLJS_MAP[scope]

    # חיפוש ההתאמה הספציפית ביותר (הארוכה ביותר)
    best_match: str | None = None
    best_match_length = 0

    for vs_scope, hljs_class in TOKEN_TO_HLJS_MAP.items():
        if scope.startswith(vs_scope + ".") or scope == vs_scope:
            if len(vs_scope) > best_match_length:
                best_match = hljs_class
                best_match_length = len(vs_scope)
        elif vs_scope.startswith(scope + ".") or vs_scope == scope:
            if len(scope) > best_match_length:
                best_match = hljs_class
                best_match_length = len(scope)

    return best_match


#: הבורר שכללי ``generate_hljs_css_from_tokens`` נכתבים תחתיו כברירת מחדל: ערכה מותאמת או משותפת באתר.
HLJS_SITE_THEME_SELECTOR_PREFIX = ':root[data-theme-type="custom"]'


def generate_hljs_css_from_tokens(
    token_colors: list[dict],
    default_foreground: str | None = None,
    default_background: str | None = None,
    selector_prefix: str = HLJS_SITE_THEME_SELECTOR_PREFIX,
) -> str:
    """
    ממיר tokenColors של VS Code ל-CSS עבור highlight.js.

    🔑 אם יש כמה scopes שממופים לאותו hljs class,
    הכלל הראשון מנצח (הספציפי יותר בד"כ מופיע קודם בקובץ VS Code).

    Args:
        token_colors: רשימת tokenColors מערכת VS Code
        default_foreground: צבע ברירת מחדל לטקסט (editor.foreground)
        default_background: צבע רקע לבלוקי קוד (editor.background)
        selector_prefix: הבורר שכל כלל נכתב תחתיו. ברירת המחדל היא ערכה של האתר; קובץ HTML מעוצב
            שאין בו את המאפיין הזה (הייצוא מהעורך הציבורי, ``EXPORT_PRESETS``) מעביר בורר משלו.

    Returns:
        CSS string עם כללים בפורמט:
        <selector_prefix> .hljs-keyword { color: #...; }
    """
    if not isinstance(token_colors, list):
        return ""

    # שימוש ב-dict כדי לדדופ כללים לפי selector
    css_by_selector: dict[str, str] = {}

    # 🆕 הוספת צבע ברירת מחדל עבור .hljs (טקסט שלא מסומן)
    # זה חשוב עבור משתנים, קבועים ואלמנטים ש-highlight.js לא מסמן
    if default_foreground and is_valid_color(str(default_foreground)):
        base_parts = [f"color: {str(default_foreground).strip()} !important"]
        if default_background and is_valid_color(str(default_background)):
            base_parts.append(f"background: {str(default_background).strip()} !important")
        css_by_selector[".hljs"] = f'{selector_prefix} .hljs {{ {"; ".join(base_parts)}; }}'

    for token in token_colors:
        if not isinstance(token, dict):
            continue

        scopes = token.get("scope", [])
        if isinstance(scopes, str):
            scopes = [scopes]
        if not isinstance(scopes, list):
            continue

        settings = token.get("settings", {})
        if not isinstance(settings, dict):
            continue

        foreground = settings.get("foreground")
        font_style = settings.get("fontStyle", "") or ""

        if not foreground or not is_valid_color(str(foreground)):
            continue

        for scope in scopes:
            hljs_class = _find_hljs_class(str(scope))
            if not hljs_class:
                continue

            # אם כבר יש כלל לזה, נדלג (הראשון מנצח)
            if hljs_class in css_by_selector:
                continue

            # CSS עם !important כדי לדרוס hljs default styles
            rule_parts = [f"color: {str(foreground).strip()} !important"]

            fs = str(font_style).lower()
            if "italic" in fs:
                rule_parts.append("font-style: italic !important")
            if "bold" in fs:
                rule_parts.append("font-weight: bold !important")
            if "underline" in fs:
                rule_parts.append("text-decoration: underline !important")

            # highlight.js classes need to work inside .hljs container
            # תומך גם ב-custom וגם ב-shared themes
            # הסלקטור צריך לעבוד כשה-theme הוא custom או shared
            css_by_selector[hljs_class] = f'{selector_prefix} {hljs_class} {{ {"; ".join(rule_parts)}; }}'

    return "\n".join(css_by_selector.values())


def _find_pygments_class(scope: str) -> str | None:
    """
    מוצא את ה-Pygments class המתאים ל-scope.

    Args:
        scope: VS Code TextMate scope (e.g., "keyword.control.import")

    Returns:
        Pygments CSS class (e.g., ".kn") או None אם אין התאמה
    """
    if not scope or not isinstance(scope, str):
        return None

    # התאמה מדויקת - עדיפות ראשונה
    if scope in TOKEN_TO_PYGMENTS_MAP:
        return TOKEN_TO_PYGMENTS_MAP[scope]

    # חיפוש ההתאמה הספציפית ביותר (הארוכה ביותר)
    best_match: str | None = None
    best_match_length = 0

    for vs_scope, py_class in TOKEN_TO_PYGMENTS_MAP.items():
        if scope.startswith(vs_scope + ".") or scope == vs_scope:
            if len(vs_scope) > best_match_length:
                best_match = py_class
                best_match_length = len(vs_scope)
        elif vs_scope.startswith(scope + ".") or vs_scope == scope:
            if len(scope) > best_match_length:
                best_match = py_class
                best_match_length = len(scope)

    return best_match


def generate_pygments_css_from_tokens(token_colors: list[dict]) -> str:
    """
    ממיר tokenColors של VS Code ל-CSS עבור Pygments.

    🔑 אם יש כמה scopes שממופים לאותו Pygments class,
    הכלל הראשון מנצח (הספציפי יותר בד"כ מופיע קודם בקובץ VS Code).

    Returns:
        CSS string עם כללים בפורמט:
        .highlight .k { color: #...; }
    """
    if not isinstance(token_colors, list):
        return ""

    # שימוש ב-dict כדי לדדופ כללים לפי selector
    css_by_selector: dict[str, str] = {}

    for token in token_colors:
        if not isinstance(token, dict):
            continue

        scopes = token.get("scope", [])
        if isinstance(scopes, str):
            scopes = [scopes]
        if not isinstance(scopes, list):
            continue

        settings = token.get("settings", {})
        if not isinstance(settings, dict):
            continue

        foreground = settings.get("foreground")
        font_style = settings.get("fontStyle", "") or ""

        if not foreground or not is_valid_color(str(foreground)):
            continue

        for scope in scopes:
            py_class = _find_pygments_class(str(scope))
            if not py_class:
                continue

            # אם כבר יש כלל לזה, נדלג (הראשון מנצח)
            if py_class in css_by_selector:
                continue

            # CSS עם !important כדי לדרוס Pygments default styles
            rule_parts = [f"color: {str(foreground).strip()} !important"]

            fs = str(font_style).lower()
            if "italic" in fs:
                rule_parts.append("font-style: italic !important")
            if "bold" in fs:
                rule_parts.append("font-weight: bold !important")
            if "underline" in fs:
                rule_parts.append("text-decoration: underline !important")

            # Selector: .highlight .k (מתאים ל-codehilite Markdown extension)
            selector = f'.highlight {py_class}'
            css_by_selector[py_class] = f'{selector} {{ {"; ".join(rule_parts)}; }}'

    return "\n".join(css_by_selector.values())


def _find_codemirror_class(scope: str) -> str | None:
    """
    מוצא את ה-CodeMirror class המתאים ל-scope.
    תומך בהתאמה חלקית (prefix matching) ומעדיף התאמה ספציפית יותר.

    לדוגמה: עבור "constant.numeric.integer.decimal":
    - יתאים ל-"constant.numeric" (6 תווים prefix) ✓
    - יתאים ל-"constant" (8 תווים prefix) ✓
    - יחזיר "constant.numeric" כי הוא הספציפי ביותר (ארוך יותר)
    """
    if not scope or not isinstance(scope, str):
        return None

    # התאמה מדויקת - עדיפות ראשונה
    if scope in TOKEN_TO_CODEMIRROR_MAP:
        return TOKEN_TO_CODEMIRROR_MAP[scope]

    # חיפוש ההתאמה הספציפית ביותר (הארוכה ביותר)
    best_match: str | None = None
    best_match_length = 0

    for vs_scope, cm_class in TOKEN_TO_CODEMIRROR_MAP.items():
        # בדיקה: האם ה-scope מתחיל ב-vs_scope
        # לדוגמה: "constant.numeric.integer" מתחיל ב-"constant.numeric"
        if scope.startswith(vs_scope + ".") or scope == vs_scope:
            if len(vs_scope) > best_match_length:
                best_match = cm_class
                best_match_length = len(vs_scope)

        # בדיקה הפוכה: האם vs_scope מתחיל ב-scope
        # לדוגמה: "constant.numeric" מתחיל ב-"constant"
        # (פחות שכיח אבל נשמר לתאימות)
        elif vs_scope.startswith(scope + ".") or vs_scope == scope:
            if len(scope) > best_match_length:
                best_match = cm_class
                best_match_length = len(scope)

    return best_match


def generate_codemirror_css_from_tokens(token_colors: list[dict]) -> str:
    """
    ממיר tokenColors של VS Code ל-CSS עבור CodeMirror.

    🔑 אם יש כמה scopes שממופים לאותו CodeMirror class,
    הכלל הראשון מנצח (הספציפי יותר בד"כ מופיע קודם בקובץ VS Code).
    """
    if not isinstance(token_colors, list):
        return ""

    # 🎨 שימוש ב-dict כדי לדדופ כללים לפי selector
    # הכלל הראשון לכל selector מנצח
    css_by_selector: dict[str, str] = {}

    for token in token_colors:
        if not isinstance(token, dict):
            continue

        scopes = token.get("scope", [])
        if isinstance(scopes, str):
            scopes = [scopes]
        if not isinstance(scopes, list):
            continue

        settings = token.get("settings", {})
        if not isinstance(settings, dict):
            continue

        foreground = settings.get("foreground")
        font_style = settings.get("fontStyle", "") or ""

        if not foreground or not is_valid_color(str(foreground)):
            continue

        for scope in scopes:
            cm_class = _find_codemirror_class(str(scope))
            if not cm_class:
                continue

            # 🔑 אם כבר יש כלל לזה, נדלג (הראשון מנצח)
            if cm_class in css_by_selector:
                continue

            # 🎨 !important נדרש כדי לדרוס inline styles של CodeMirror themes
            rule_parts = [f"color: {str(foreground).strip()} !important"]

            fs = str(font_style).lower()
            if "italic" in fs:
                rule_parts.append("font-style: italic !important")
            if "bold" in fs:
                rule_parts.append("font-weight: bold !important")
            if "underline" in fs:
                rule_parts.append("text-decoration: underline !important")

            # חשוב: אנחנו תומכים גם ב-Shared Themes, לכן משתמשים ב-data-theme-type="custom"
            # (במקום data-theme="custom" הקשיח)
            css_by_selector[cm_class] = (
                f':root[data-theme-type="custom"] {cm_class} {{ {"; ".join(rule_parts)}; }}'
            )

    return "\n".join(css_by_selector.values())


# 🎨 הבוררים של CodeMirror ש-``sanitize_codemirror_css`` ו-``sanitize_syntax_css`` מקבלים: tok- (CodeMirror 6
# classHighlighter) ו-cm- (legacy), גם משורשרים — עד 3 classes (לדוג' ``.tok-variableName.tok-definition.tok-local``).
_CODEMIRROR_SINGLE_CLASS = r'(\.tok-[a-zA-Z0-9_-]+|\.cm-[a-z0-9_-]+)'
_CODEMIRROR_SELECTOR_RE = re.compile(f'^{_CODEMIRROR_SINGLE_CLASS}({_CODEMIRROR_SINGLE_CLASS}){{0,2}}$')

# הבוררים של highlight.js ש-``generate_hljs_css_from_tokens`` כותב: מחלקה ``hljs-`` ועד שלוש מחלקות-המשך
# (``.hljs-title.function_``, ‏``.hljs-title.class_.inherited__``). בלי ``.hljs`` לבד: הכלל הבסיסי של הערכה
# (צבע ורקע לכל הבלוק) אינו כלל של טוקן. ``rebase_hljs_css`` מקבל רק את הבוררים האלה, ו-``sanitize_syntax_css``
# מקבל בנוסף את הכלל הבסיסי (``_HLJS_BASE_SELECTOR``).
_HLJS_SELECTOR_RE = re.compile(r'^\.hljs-[a-zA-Z0-9_-]+(\.[a-zA-Z0-9_-]+){0,3}$')

#: הכלל הבסיסי ש-``generate_hljs_css_from_tokens`` כותב לכל הבלוק: צבע הטקסט ש-highlight.js לא סימן, ורקע העורך.
#: הוא הכלל היחיד שמותר בו ``background``.
_HLJS_BASE_SELECTOR = ".hljs"

#: הבוררים של Pygments ש-``generate_pygments_css_from_tokens`` כותב: ``.highlight`` ואחריו מחלקת טוקן קצרה של
#: Pygments (``.k``, ‏``.s2``, ‏``.nt``). המחולל כותב אותם **בלי** הקידומת של ערכה מותאמת, וכך גם ערכה אישית מקבלת
#: אותם, ולכן ``sanitize_syntax_css`` מקבל אותם רק בלי קידומת.
_PYGMENTS_SELECTOR_RE = re.compile(r"^\.highlight \.[a-z][a-z0-9]{0,2}$")

#: הקידומת שכללי ערכה מותאמת או משותפת כתובים תחתיה בעמודי האתר — אותה קידומת של כללי highlight.js.
_CUSTOM_THEME_RULE_PREFIX = HLJS_SITE_THEME_SELECTOR_PREFIX

#: הקידומות שמתקבלות בקלט: הפורמט הישן (``data-theme="custom"``) והחדש (``data-theme-type="custom"``), כדי לשמור
#: תאימות לאחור לערכות קיימות. כלל תקין יוצא תמיד תחת ``_CUSTOM_THEME_RULE_PREFIX``.
_CUSTOM_THEME_INPUT_PREFIXES = (
    ':root[data-theme="custom"]',
    ':root[data-theme-type="custom"]',
)

#: תבניות שחוסמות שורה שלמה, לפני כל ניתוח שלה.
_RULE_DANGEROUS_PATTERNS = (
    "url(",
    "expression(",
    "javascript:",
    "data:",
    "behavior:",
    "binding:",
    "@import",
    "@charset",
    "<",
    ">",
    "/*",
    "*/",
    "\\",
)

#: 🔒 הגנה מפני ReDoS / קלט חריג: שורה ארוכה מזה אינה נבדקת בכלל.
_MAX_RULE_LINE_LENGTH = 500

#: שורה שכולה הערה, כמו הכותרות ש-``parse_vscode_theme`` כותב בין הקבוצות (``/* CodeMirror syntax highlighting */``).
#: היא אינה כלל, ולכן ``sanitize_syntax_css`` משמיט אותה בלי לספור אותה ככלל שנזרק.
_COMMENT_ONLY_LINE_RE = re.compile(r"^/\*[^*]*\*/$")


class SanitizedSyntaxCss(NamedTuple):
    """התוצאה של ``sanitize_syntax_css``: ה-CSS הנקי, וכמה כללים בקלט לא עברו."""

    css: str
    dropped: int


def sanitize_codemirror_css(css: str) -> str:
    """
    🔒 מנקה CSS של CodeMirror (syntax_css) כדי למנוע CSS injection.

    מאפשר רק חוקים בפורמט:
    :root[data-theme-type="custom"] .<tok|cm>-<token> { color: <HEX/RGB/RGBA>; [font-style: italic;] [font-weight: bold;] [text-decoration: underline;] }

    תומך גם ב-tok- classes (CodeMirror 6 classHighlighter) וגם ב-cm- classes (legacy).
    """
    return _sanitize_custom_theme_rules(css, _CODEMIRROR_SELECTOR_RE, _CUSTOM_THEME_RULE_PREFIX)


def sanitize_syntax_css(css: str) -> SanitizedSyntaxCss:
    """🔒 מנקה ``syntax_css`` שלם של ערכה לפני שמירה: כל קבוצות הכללים ש-``parse_vscode_theme`` מייצר, ורק אותן.

    ``parse_vscode_theme`` כותב שלוש קבוצות, אחת לכל מנוע צביעה, וכל אחת עוברת כאן עם הבורר שהמחולל שלה כותב:

    - CodeMirror (``generate_codemirror_css_from_tokens``): תחת הקידומת של ערכה מותאמת, בורר ``_CODEMIRROR_SELECTOR_RE``.
    - highlight.js (``generate_hljs_css_from_tokens``): תחת אותה קידומת, בורר ``_HLJS_SELECTOR_RE``, וגם הכלל הבסיסי
      ``_HLJS_BASE_SELECTOR`` — הכלל היחיד שמותר בו ``background``.
    - Pygments (``generate_pygments_css_from_tokens``): בלי קידומת, בורר ``_PYGMENTS_SELECTOR_RE``.

    ההצהרות ברשימה הסגורה של ``_clean_rule_declarations``, וכל צבע עובר את ``sanitize_css_value``. כלל תקין יוצא בפורמט
    שהמחולל כותב, כך שערכה ציבורית מקבלת את מה שהערכה האישית שממנה פורסמה מקבלת.

    ``dropped`` סופר כל שורה שאינה ריקה, אינה הערה בלבד (``_COMMENT_ONLY_LINE_RE``) ולא עברה. על הפלט של
    ``parse_vscode_theme`` הוא אפס (``tests/services/test_sanitize_syntax_css.py``), ולכן ערך חיובי אומר שהקלט לא נוצר
    במחולל של היום: ערכה ישנה בפורמט קודם, או טקסט שנערך ביד.

    ערוץ הכשל היחיד הוא ``TypeError`` על קלט שאינו מחרוזת: הקוראים בודקים את הסוג לפני כן, וסוג אחר כאן הוא באג.
    """
    if not isinstance(css, str):
        raise TypeError(f"sanitize_syntax_css expects str, got {type(css).__name__}")

    safe_rules: list[str] = []
    dropped = 0
    for raw_line in css.splitlines():
        line = raw_line.strip()
        if not line or _COMMENT_ONLY_LINE_RE.match(line):
            continue
        rule = _sanitize_syntax_rule(line)
        if rule is None:
            dropped += 1
            continue
        safe_rules.append(rule)
    return SanitizedSyntaxCss("\n".join(safe_rules), dropped)


def _sanitize_syntax_rule(line: str) -> str | None:
    """כלל אחד של ``sanitize_syntax_css``, או ``None`` כשהוא לא שייך לאף קבוצה או שהצהרה בו פסולה."""
    parts = _split_rule_line(line)
    if parts is None:
        return None
    prefix, selector, body = parts

    allow_background = False
    if prefix is None:
        if not _PYGMENTS_SELECTOR_RE.match(selector):
            return None
        out_selector = selector
    elif _CODEMIRROR_SELECTOR_RE.match(selector) or _HLJS_SELECTOR_RE.match(selector):
        out_selector = f"{_CUSTOM_THEME_RULE_PREFIX} {selector}"
    elif selector == _HLJS_BASE_SELECTOR:
        out_selector = f"{_CUSTOM_THEME_RULE_PREFIX} {selector}"
        allow_background = True
    else:
        return None

    decls = _clean_rule_declarations(body, allow_background=allow_background)
    if decls is None:
        return None
    return _format_rule(out_selector, decls)


def rebase_hljs_css(css: str, selector_prefix: str, *, include_base: bool = False) -> str:
    """🔒 כללי highlight.js מתוך ``syntax_css`` של ערכה מיובאת, תחת ``selector_prefix`` במקום הקידומת של האתר.

    ``parse_vscode_theme`` כותב את כללי highlight.js תחת ``HLJS_SITE_THEME_SELECTOR_PREFIX``, שמתאים רק בעמודי האתר
    (``:root[data-theme-type="custom"]``), ו-``tokenColors`` עצמם לא נשמרים עם הערכה — כך שאי אפשר לחשב אותם מחדש.
    הפונקציה לוקחת את הכללים השמורים ומחזירה אותם תחת קידומת אחרת (בייצוא: ``EXPORT_HLJS_SELECTOR_PREFIX``; בערכת
    מסמך: ``MD_DOC_THEME_ROOT_SELECTOR``, ב-``build_md_doc_theme_css``).

    הטקסט מגיע מהמסד, ולכן הוא עובר אותו ניקוי של ``sanitize_codemirror_css``, שורה-שורה: רק בורר ``hljs-``, רק
    ``color`` תקין ו-``font-style: italic`` / ``font-weight: bold`` / ``text-decoration: underline``. כל השאר —
    כללי CodeMirror ו-Pygments שבאותו ``syntax_css`` — לא עובר.

    הכלל הבסיסי ``.hljs`` (צבע הטקסט ש-highlight.js לא סימן, ורקע העורך) עובר רק עם ``include_base``, באותו ניקוי של
    ``sanitize_syntax_css`` (הכלל היחיד שמותר בו ``background``). הייצוא משמיט אותו ושומר על צבעי הקוד של התבנית;
    ערכת המסמך צריכה אותו, כדי שהטקסט הרגיל בבלוק קוד ייצבע כמו כשהערכה היא ערכת הממשק.
    """
    return _sanitize_custom_theme_rules(
        css,
        _HLJS_SELECTOR_RE,
        selector_prefix,
        base_selector=_HLJS_BASE_SELECTOR if include_base else None,
    )


#: השורש של ערכת מסמך: כרטיס "תצוגת Markdown" (``#mdCard`` ב-``webapp/templates/md_preview.html``) כשיש עליו
#: ``data-md-doc-theme``, ורק כשערכת הממשק מותאמת או ציבורית. בערכה מובנית הכרטיס נשאר בערכת הממשק: הכללים שהערכות
#: המובנות מחילות על הכרטיס שונים מאלה של ערכה מותאמת, ולא רק במשתנים, ולכן משתני ערכת המסמך לבדם לא היו צובעים אותו
#: כמו כשהיא ערכת הממשק. ``data-theme`` ולא ``data-theme-type``: סנכרון הערכה בין טאבים (``initThemeCrossTabSync``
#: ב-``base.html``) מחליף את ``data-theme`` לערכה מובנית ומשאיר את ``data-theme-type``. אותו בורר כתוב גם בקבצים
#: שאינם קוד פייתון — ``base.html`` (ברירות המחדל של הצבעים), ``md-content-colors.css`` (הנייר),
#: ``markdown-enhanced.css`` (משתני הקטעים המתקפלים והסימון) ו-``md_preview.html`` (רקע הכרטיס) — ו-
#: ``MD_DOC_THEME_SELECTOR_FILES`` ב-``tests/test_md_doc_theme.py`` דורש שבכל אחד מהם הוא זהה לזה.
#: docs/webapp/custom_themes_guide.rst, md-doc-theme.
#:
#: ``MD_DOC_THEME_UI_CONDITION`` הוא החצי של התנאי על ערכת הממשק, בנפרד, בשביל מי שצריך לדעת אם ערכת מסמך חלה בלי
#: שיש לו כרטיס: מודאל הערכות שבסרגל הניווט (``initThemePicker`` ב-``base.html``) מקבל אותו דרך משתנה Jinja ומציג
#: הערה כשהוא לא מתקיים.
MD_DOC_THEME_UI_CONDITION = ':root:is([data-theme="custom"], [data-theme^="shared:"])'
MD_DOC_THEME_ROOT_SELECTOR = f'{MD_DOC_THEME_UI_CONDITION} #mdCard[data-md-doc-theme]'

#: מה שמוסיפים לבורר של כלל highlight.js של ערכת הממשק כדי שלא יחול בתוך ערכת מסמך. ``:where()`` כדי שהספציפיות של
#: הכלל לא תשתנה — הכללים האלה הם ``!important``, ומתחרים בכללים אחרים לפי הספציפיות.
_OUTSIDE_MD_DOC_THEME = f":not(:where({MD_DOC_THEME_ROOT_SELECTOR} *))"


def exclude_md_doc_theme_from_hljs_css(css: str) -> str:
    """ה-``syntax_css`` של ערכת הממשק, כשכללי highlight.js שבו לא חלים בתוך ערכת מסמך (``MD_DOC_THEME_ROOT_SELECTOR``).

    ``base.html`` מזריק את הכללים של ערכת הממשק לכל העמוד, עם ``!important``. בעמוד שיש בו ערכת מסמך הם היו דורסים את
    צבעי התחביר שלה בבלוקי הקוד של המסמך — וגם צבע שערכת המסמך לא קובעת היה מגיע מערכת הממשק. כאן כל כלל highlight.js
    (הכלל הבסיסי ``.hljs`` וכללי ``.hljs-*``) מקבל ``_OUTSIDE_MD_DOC_THEME``, והטקסט שלו נשאר כמו שהוא: הוא מגיע מהמסד
    ומוזרק היום בלי ניקוי, והפונקציה הזו לא משנה את זה. כל שורה אחרת — CodeMirror, ‏Pygments, הערות, ושורה שאינה כלל
    בשורה אחת — יוצאת כמו שנכנסה; כלל highlight.js בצורה כזו (ערכה ישנה או CSS שנערך ביד) ממשיך לחול גם בתוך הכרטיס.
    ``base.html`` קורא לה רק בעמוד שיש בו ערכת מסמך, ולכן בכל עמוד אחר ה-CSS לא משתנה בתו.
    """
    if not css or not isinstance(css, str):
        return ""
    out: list[str] = []
    for raw_line in css.splitlines():
        line = raw_line.strip()
        parts = _split_rule_line(line) if line else None
        if parts is not None and parts[0] is not None and (
            parts[1] == _HLJS_BASE_SELECTOR or _HLJS_SELECTOR_RE.match(parts[1])
        ):
            prefix, selector, body = parts
            out.append(f"{prefix} {selector}{_OUTSIDE_MD_DOC_THEME} {{ {body} }}")
        else:
            out.append(raw_line)
    return "\n".join(out)


def build_md_doc_theme_css(variables: object, syntax_css: object) -> str:
    """ה-CSS של ערכת מסמך — ``<style id="md-doc-theme">`` ב-``webapp/templates/md_preview.html``.

    המטרה: כל מה שבתוך הכרטיס ייראה בדיוק כמו כשהערכה היא ערכת הממשק. משתנים עוברים בירושה, ולכן הכרטיס מקבל את
    המשתנים של הערכה, אבל שלושה דברים נשארים מערכת הממשק אם לא מטפלים בהם, וכל אחד מטופל כאן או במקום שמוזכר:

    - **משתנה ברשימה הלבנה שהערכה לא מצהירה עליו** — למשל ווי הדריסה של צבעי המסמך (הכותרות של morass) — היה עובר
      לכרטיס מערכת הממשק. כאן הוא ``initial``, כלומר "לא מוגדר", כמו בערכה שאינה מצהירה עליו. הכלל ב-``:where()``,
      בספציפיות אפס, ולכן ברירות המחדל של הצבעים ב-``base.html`` (שחלות גם על השורש הזה) גוברות עליו — משתנה כמו
      ``--secondary`` חוזר לערך של ``:root`` ולא נשאר ריק — והמשתנים של הערכה, שבאים אחריהן, גוברים על שתיהן.
    - **משתנים שנגזרים ממשתנים אחרים** ומוצהרים על ``:root`` (הנייר, הקטעים המתקפלים) מחושבים פעם אחת שם ועוברים
      כצבע סופי. הבלוקים שלהם ב-``md-content-colors.css`` וב-``markdown-enhanced.css`` חלים גם על השורש הזה.
    - **צבעי התחביר**: הכללים של הערכה (כולל הכלל הבסיסי) תחת ``:where(<השורש>)``, ו-
      ``exclude_md_doc_theme_from_hljs_css`` מוציא משם את אלה של ערכת הממשק. ``:where()`` כדי שהיחס בינם לבין
      הכללים של ``md-content-colors.css`` יישאר כמו בעמוד שהערכה היא ערכת הממשק בו — למשל
      ``background: transparent !important`` על ``.hljs`` ממשיך לגבור.

    הקלט מגיע מהמסד: המשתנים עוברים ``validate_and_sanitize_theme_variables`` (רשימה לבנה וצבעים בלבד), וצבעי התחביר
    את הניקוי של ``rebase_hljs_css``. מה שיוצא בטוח להזרקה לתוך ``<style>``.
    """
    clean_vars = validate_and_sanitize_theme_variables(variables)
    unset = sorted(ALLOWED_VARIABLES_WHITELIST - clean_vars.keys())
    parts: list[str] = []
    if unset:
        resets = " ".join(f"{name}: initial;" for name in unset)
        parts.append(f":where({MD_DOC_THEME_ROOT_SELECTOR}) {{ {resets} }}")
    if clean_vars:
        declarations = " ".join(f"{k}: {v};" for k, v in clean_vars.items())
        parts.append(f"{MD_DOC_THEME_ROOT_SELECTOR} {{ {declarations} }}")
    hljs = rebase_hljs_css(
        syntax_css if isinstance(syntax_css, str) else "",
        f":where({MD_DOC_THEME_ROOT_SELECTOR})",
        include_base=True,
    )
    if hljs:
        parts.append(hljs)
    return "\n".join(parts)


def _sanitize_custom_theme_rules(
    css: str,
    selector_re: re.Pattern,
    output_prefix: str,
    *,
    base_selector: str | None = None,
) -> str:
    """הניקוי המשותף: כללים בשורה אחת, תחת הקידומת של ערכה מותאמת (בפורמט הישן או החדש), שהבורר שלהם תואם
    ל-``selector_re`` וההצהרות שלהן ברשימה הסגורה. כל כלל תקין יוצא תחת ``output_prefix``. ``base_selector`` — בורר
    נוסף שמתקבל כמו שהוא, עם ``background`` (הכלל הבסיסי של highlight.js, ב-``rebase_hljs_css``)."""
    if not css or not isinstance(css, str):
        return ""

    safe_rules: list[str] = []
    for raw_line in css.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = _split_rule_line(line)
        if parts is None:
            continue
        prefix, selector, body = parts
        if prefix is None:
            continue
        is_base = base_selector is not None and selector == base_selector
        if not is_base and not selector_re.match(selector):
            continue
        decls = _clean_rule_declarations(body, allow_background=is_base)
        if decls is None:
            continue
        # ``sanitize_codemirror_css`` מנרמל תמיד לפורמט החדש, כדי שיתפוס גם custom וגם shared (דרך data-theme-type).
        safe_rules.append(_format_rule(f"{output_prefix} {selector}", decls))

    return "\n".join(safe_rules)


def _split_rule_line(line: str) -> tuple[str | None, str, str] | None:
    """מפרק שורה לכלל אחד: ``(קידומת או None, בורר, גוף)``. ``None`` כשהשורה אינה כלל בטוח בשורה אחת.

    הקידומת היא אחת מ-``_CUSTOM_THEME_INPUT_PREFIXES``, או ``None`` כשהשורה לא מתחילה באף אחת מהן — ואז הבורר הוא
    כל מה שלפני ``{``. כל קורא מחליט בעצמו אילו בוררים הוא מקבל עם קידומת ובלעדיה.
    """
    if len(line) > _MAX_RULE_LINE_LENGTH:
        return None

    # חסימת תבניות מסוכנות במפורש
    lower = line.lower()
    if any(p in lower for p in _RULE_DANGEROUS_PATTERNS):
        return None

    # 🔒 אבטחה/ביצועים: הימנעות מ-Regex כבד על קלט לא נשלט (ReDoS)
    open_idx = line.find("{")
    close_idx = line.rfind("}")
    if open_idx == -1 or close_idx == -1 or close_idx < open_idx:
        return None
    if line[close_idx + 1 :].strip():
        return None

    before = line[:open_idx].strip()
    body = line[open_idx + 1 : close_idx].strip()

    prefix = next((p for p in _CUSTOM_THEME_INPUT_PREFIXES if before.startswith(p)), None)
    selector = before[len(prefix) :].strip() if prefix else before
    if not selector:
        return None
    return prefix, selector, body


def _clean_rule_declarations(body: str, *, allow_background: bool) -> list[str] | None:
    """ההצהרות של כלל, מנורמלות ועם ``!important``, או ``None`` כשאחת מהן מחוץ לרשימה הסגורה.

    הרשימה: ``color`` (חובה), ``font-style: italic``, ``font-weight: bold``, ``text-decoration: underline``, ו-
    ``background`` רק כש-``allow_background``. כל צבע עובר את ``sanitize_css_value``.
    """
    decls = [d.strip() for d in body.split(";") if d.strip()]
    if not decls:
        return None

    out_parts: list[str] = []
    for d in decls:
        if ":" not in d:
            return None
        prop, val = d.split(":", 1)
        prop = prop.strip().lower()
        val = val.strip()
        # 🎨 הסר !important לצורך וולידציה, נוסיף אותו בחזרה אחר כך
        if val.lower().endswith("!important"):
            val = val[: -len("!important")].strip()

        if prop == "color" or (prop == "background" and allow_background):
            clean = sanitize_css_value(val)
            if not clean:
                return None
            out_parts.append(f"{prop}: {clean} !important")
        elif prop == "font-style":
            if val.lower() != "italic":
                return None
            out_parts.append("font-style: italic !important")
        elif prop == "font-weight":
            if val.lower() != "bold":
                return None
            out_parts.append("font-weight: bold !important")
        elif prop == "text-decoration":
            if val.lower() != "underline":
                return None
            out_parts.append("text-decoration: underline !important")
        else:
            return None

    # חייב להיות לפחות color
    if not any(p.startswith("color:") for p in out_parts):
        return None
    return out_parts


def _format_rule(selector: str, decls: list[str]) -> str:
    """כלל בשורה אחת, בפורמט שהמחוללים כותבים."""
    return f'{selector} {{ {"; ".join(decls)}; }}'


def export_theme_to_json(theme: dict) -> str:
    """מייצא ערכה לפורמט JSON להורדה."""
    export_data = {
        "name": (theme or {}).get("name", "Exported Theme"),
        "description": (theme or {}).get("description", ""),
        "version": "1.0",
        "variables": (theme or {}).get("variables", {}),
    }
    return json.dumps(export_data, indent=2, ensure_ascii=False)

