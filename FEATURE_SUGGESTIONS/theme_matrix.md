# Theme Matrix (תצוגה מקוצרת)

הטבלה הזו מהווה חיבור מהיר בין פלטות הצבעים לבין מדריך היישום. היא לא מחליפה את המסמכים המלאים אלא עוזרת לסמן במהירות אילו טוקנים קריטיים לכל ערכת נושא.

> **מקורות:**  
> - מדריך ארכיטקטורה: [`docs/webapp/theming_and_css.rst`](../docs/webapp/theming_and_css.rst)  
> - פירוט פלטות: [`webapp/FEATURE_SUGGESTIONS/webapp_theme_palettes.md`](../webapp/FEATURE_SUGGESTIONS/webapp_theme_palettes.md)

## כיסוי טוקנים חובה

| קבוצה | Dark / Dim / Nebula | Classic | Ocean | Forest | Rose Pine Dawn | High Contrast |
| --- | --- | --- | --- | --- | --- | --- |
| ``--bg-*`` + ``--text-*`` | מוגדרים מלא ב-`:root[data-theme]` | ✔️ | ✔️ (חובה בגרסאות כחול) | ✔️ (ירוק מלא) | ✔️ (ערכי ורוד/קרם) | נתון ב-`high-contrast.css` בלבד |
| ``--card-*`` | ✔️ | ✔️ | ✔️ | ✔️ | ✔️ | ✔️ (שחור/לבן) |
| ``--glass*`` | ✔️ (הלוגיקה ב-`dark-mode.css`) | משתמש בברירת המחדל השקופה | Override חצי שקוף כחול | Override חצי שקוף ירוק | Override ורוד שקוף | לבן שקוף + גבול לבן |
| ``--btn-primary-*`` | `color-mix` על סמך ``--bg-tertiary`` | טקסט כהה על לבן | טקסט כחול כהה על לבן | טקסט ירוק כהה על לבן | `color-mix` עם ורוד | שחור/לבן/צהוב בלבד |
| ``--md-surface`` / ``--md-text`` | כהה אחיד | כהה מותאם (`#15141f`) | כהה כחול (`#1a365d`) | כהה ירוק (`#1a4731`) | נשאר כהה כדי להגן על Highlight | שחור/לבן בהתאם לחוקים |
| ``--md-paper-bg`` / ``--md-paper-text`` | ``--bg-primary`` / ``--text-primary`` (בלוק ב-`md-content-colors.css`) | לבן (`:root`) | לבן (`:root`) | לבן (`:root`) | לבן (`:root`) | לבן (`:root`) |
| ``--link-color`` | Nebula מגדירה בבלוק שלה; Dark ו-Dim יורשות מ-`:root` | מוגדר בבלוק (אותו ערך של `:root`) | יורש מ-`:root` | — | יורש מ-`:root` | מוגדר ב-`high-contrast.css`, ולקישורים במסמך כלל `!important` משלו ב-`md-content-colors.css` (חל גם בתצוגה החיה) |
| ``--split-preview-*`` | מוגדר בערכי ברירת מחדל ב-`split-view.css` | ✔️ | ✔️ (rgba בגוון כחול) | ✔️ (rgba ירוק) | ✔️ (rgba סגלגל) | ✔️ (שחור/לבן/צהוב) |
| ``--ck-toast-*`` | Override כהה ב-`toast.css` | ברירת המחדל הבהירה | ברירת המחדל הבהירה | ברירת המחדל הבהירה | ברירת המחדל הבהירה | שחור/לבן ייעודי |
| ``--search-*`` | משתמש בערכי ברירת מחדל כהים | צל ייחודי `rgba(7,7,31,0.35)` | צל כחול + הדגשת info | צל ירוק | מדגיש צבעי עץ | שחור/לבן עם צהוב (WCAG) |

## בדיקות רגרסיה

- **FOUC** – ודאו ש־`<html data-theme>` נקבע לפני טעינת CSS (ראו הסקריפט ב‑`base.html`).  
- **Live Preview** – במצב Markdown על הנייר של המסמך (`--md-paper-*`), ו‑`--split-*` למסגרת, לשורות הסטטוס ולמצבי קוד ו‑HTML.  
- **Live Preview – תוכן Markdown** – הצבעים של ציטוט, טבלה, בלוק קוד, צבעי התחביר, קוד בשורה, סימון וקישורים הם של המסמך: `webapp/static/css/md-content-colors.css`, שתצוגת המסמך והתצוגה החיה טוענות שתיהן, והטוקנים שלו מוצהרים על `#md-content` לכל ערכה. גם הפריסה משותפת, ב‑`webapp/static/css/md-content-layout.css`, ובה בלוק הקוד עם פס הכותרת וכפתור ההעתקה (שקורא את `--md-code-copy-*`), שנבנים ב‑`md-code-blocks.js` בשתי התצוגות. `tests/test_live_preview_paper_browser.py` משווה בדפדפן את הצבעים ואת הפריסה של התצוגה החיה לאלה של תצוגת המסמך בכל ערכה, כולל ערכה מיובאת כהה ובהירה, ו‑`tests/test_live_preview_blockquote_browser.py` מודד את הפריסה בשני העמודים. ראו `docs/webapp/theming_and_css.rst`, סעיף "Markdown Viewer ו‑Split View".
- **High Contrast** – אסור להשתמש ב־`rgba` מלבד הערכים המוגדרים בקובץ הייעודי.  
- **Custom Theme** – ברגע שמזריקים ערכים ל‑``<style id="user-custom-theme">`` חובה לכסות את הטוקנים מהרשימה לעיל.
- **משטח קשיח שמספק טוקנים לרכיב שבתוכו** – ``--details-*``/``--summary-*`` (בבעלות ``markdown-enhanced.css``) אינם בטבלה שלמעלה, ואין להם "כיסוי" לבדוק פר-ערכה. מה שכן צריך לוודא: ש-``sticky-md-render.css`` ממשיך להצהיר עליהם על ``.sticky-note``, ושהגוף של תגובה בשרשור (``.sticky-thread-comment-body`` ב-``sticky-notes.css``) מצהיר עליהם שוב בניגודיות גבוהה, כי שם הכרטיס שחור. הפתק הוא נייר בהיר קבוע שאינו עוקב אחרי הערכה, ורכיב שמרונדר בתוכו וקורא טוקן ערכה מקבל ערך שנבחר לרקע אחר — נמדד 1.09:1 בגוף הבלוק בערכה מיובאת כהה. ``tests/sticky-notes-target.test.js`` אוכף את הכיסוי, וטוקן שביעי שיתווסף לרכיב מפיל אותו. ראו `docs/webapp/theming_and_css.rst` בסעיף החריגים.
- **ווי דריסה (opt-in)** – הטוקנים ברשימה הלבנה שמסתיימים ב-``-override`` (למשל ``--collections-link-override``) אינם בטבלה שלמעלה בכוונה: אין להם ערך בשום ערכה, ולכן אין להם "כיסוי" לבדוק. הם קיימים כדי שערכה מיובאת בודדת תוכל לדרוס צבע לעצמה, וכל כלל שצורך אותם נופל לערך שנצבע בו היום כשהערכה שותקת. הבדיקה כאן הפוכה: ודאו שהטוקן **לא** קיבל ערך ברירת מחדל בשום קובץ, אחרת הדריסה הפכה גורפת. ראו `docs/webapp/theming_and_css.rst` בסעיף החריגים.
- **טוקני הרכיב של תצוגת ה-Markdown** – ``--md-preview-border`` ו-``--md-preview-accent`` (ב-``markdown-preview.css``, על ``.markdown-preview-container``) אינם בטבלה שלמעלה בכוונה: הם קוראים את ``--border-color`` ו-``--accent-blue`` של העמוד, ובעמוד שלא מגדיר אותם — עמוד הקבצים, שלא טוען את ``repo-browser.css`` — נופלים לפלטה של דפדפן הקוד. מה שצריך לוודא: שכל כלל בקובץ המשותף קורא רק טוקן שמוגדר בכל עמוד שטוען אותו, ושה-fallback שווה לפלטה. ``tests/test_markdown_preview_tokens.py`` אוכף את שניהם. ראו `docs/webapp/theming_and_css.rst` בסעיף החריגים.
- **טוקני החלון של הסוכן, "סכם את המסמך" ו"תעשה סדר"** – ``--agent-dialog-*`` (ב-``webapp/static/css/agent-dialog.css``, על ``.agent-surface``) אינם בטבלה שלמעלה בכוונה: כולם נגזרים מ-``--md-paper-bg`` ומ-``--md-paper-text`` ב-``color-mix``, ולכן הם עוקבים אחרי הנייר של כל ערכה, ואינם ברשימה הלבנה. מה שצריך לוודא: שהטקסט, הרמזים, השבבים והכפתור ההפוך קריאים על הנייר בכל ערכה מובנית — ``test_the_text_on_the_paper_reads_in_every_theme`` ב-``tests/test_md_summary_browser.py`` מודד את "סכם" בכל ערכה של ``BUILTIN_THEMES`` (``services/shared_theme_service.py``). "תעשה סדר" מוצג רק בערכה של העורך הציבורי, ו-``test_every_text_is_readable_on_its_background`` ב-``tests/test_editor_tidy_browser.py`` מודד אותו בה. ערכה מיובאת או ציבורית אינה נמדדת שם. ראו `docs/webapp/theming_and_css.rst` בטבלת הטוקנים.
- **טוקני הצ'קליסט "צעדים ראשונים" בדשבורד** – ``--first-steps-*`` (בבלוק ה-``<style>`` של ``webapp/templates/dashboard.html``) אינם בטבלה שלמעלה בכוונה: הם נגזרים מ-``--success`` ומ-``--glass*`` של כל ערכה, ואינם ברשימה הלבנה. ל-High Contrast יש להם בלוק משלו, בצהוב, שחור ולבן ובלי שקיפות. מה שצריך לוודא: שהוי, הפס והמסגרת של הצעד הבא נראים בכל ערכה. ראו `docs/webapp/theming_and_css.rst` בטבלת הטוקנים.
- **טוקני הכרטיס "גיבוי אוטומטי ל-Drive" בהגדרות** – ``--backup-inset`` ו-``--backup-quiet`` (``webapp/static/css/drive-backup-card.css``) אינם בטבלה שלמעלה בכוונה: הם נגזרים מ-``--code-bg`` (או מ-``--nested-card-bg-override`` של ערכה מיובאת) ומ-``--text-secondary`` של כל ערכה, ואינם ברשימה הלבנה. ב-Rose Pine Dawn הטקסט המשני מוכהה, וב-High Contrast יש בלוק משלו בלי שקיפות. מה שצריך לוודא: שהטקסט המשני נקרא על המשבצות ועל הרשימות בכל ערכה. ראו `docs/webapp/theming_and_css.rst` בטבלת הטוקנים.
- **טוקני ההתאמות של החיפוש בתוך קובץ בדפדפן הריפו** – ``--in-file-search-hit-bg``, ``--in-file-search-hit-active-bg``, ``--in-file-search-hit-text`` ו-``--in-file-search-hit-halo`` (בפלטה שב-``:root`` של ``repo-browser.css``) אינם בטבלה שלמעלה בכוונה: יש להם ערך אחד בכל הערכות, כמו שאר הדגשות החיפוש בדפדפן הריפו, והם לא ברשימה הלבנה. מה שצריך לוודא: שהטקסט השחור קריא על הצהוב ועל הכתום, ושהטבעת של ההתאמה הפעילה — שחורה צמודה ולבנה סביבה — נראית על הרקע של התצוגה בכל ערכה. ``tests/test_repo_browser_in_file_search_browser.py`` מודד את הטבעת בכל ערכה. ראו `docs/webapp/theming_and_css.rst` בטבלת הטוקנים, ו-`docs/webapp/code-browser.rst` בסעיף על החיפוש בתצוגה המרונדרת.
- **טוקני עמודת הקריאה** – ``--md-reading-column-max``, ``--md-reading-line-height``, ``--md-inline-code-pad-block`` ו-``--md-inline-code-pad-inline`` (ב-``webapp/static/css/md-reading-tokens.css``, על ``:root``), ו-``--md-paper-bleed`` (על ``#md-content`` ב-``md_preview.html``), אינם בטבלה שלמעלה בכוונה: הם ערכי פריסה ולא צבע — רוחב הנייר, הריווח בין השורות והריפוד של קוד בשורה — זהים בכל ערכה, ואין לאף ערכה מה לדרוס בהם. מה שצריך לוודא: שכל תבנית שטוענת את ``md-content-layout.css`` או את ``reader.css`` טוענת את הקובץ לפניהם, ושאין בהם עותק מוקלד של הערכים. ``tests/test_md_reading_tokens.py`` אוכף את שניהם. ראו `docs/webapp/theming_and_css.rst`, הבולט "עמודת הקריאה".

---

## שמירת משתנים בפרסום ערכה לציבורית

בעת פרסום ערכה אישית לציבורית, יש לוודא ששדות אלו נשמרים:

| שדה | תיאור | מקור |
|-----|-------|------|
| `colors` | משתני CSS | מיזוג: `originalVariables` + `formValues` |
| `syntax_css` | CSS להדגשת תחביר | `currentThemeSyntaxCss` |
| `syntax_colors` | מילון צבעים דינמי | `currentThemeSyntaxColors` |

### קוד המיזוג (theme_builder.html)

```javascript
// שמירת משתנים מקוריים בטעינת ערכה
currentThemeOriginalVariables = { ...theme.variables };
currentThemeSyntaxCss = theme.syntax_css || '';
currentThemeSyntaxColors = theme.syntax_colors || {};

// בפרסום - מיזוג
const colors = {
  ...currentThemeOriginalVariables,  // --link-color, --code-bg, etc.
  ...collectThemeValues(),           // ערכי הטופס
};
```

### Whitelist (משתנים מותרים)

רק משתנים אלו יישמרו (מוגדר ב-`theme_parser_service.py`):

```
# Level 1
--primary, --primary-hover, --primary-light, --secondary
--success, --warning, --error, --danger-bg, --danger-border
--glass, --glass-blur, --glass-border, --glass-hover

# Level 2 - רקע/טקסט
--bg-primary, --bg-secondary, --bg-tertiary
--text-primary, --text-secondary, --text-muted
--border-color, --shadow-color, --card-bg, --card-border
--navbar-bg, --input-bg, --input-border, --link-color
--code-bg, --code-text, --code-border

# Level 2 - כפתורים
--btn-primary-bg, --btn-primary-color, --btn-primary-border
--btn-primary-shadow, --btn-primary-hover-bg, --btn-primary-hover-color

# Level 2 - Markdown
--md-surface, --md-text
--md-inline-code-bg, --md-inline-code-border, --md-inline-code-color
--md-table-bg, --md-table-border, --md-table-header-bg
--md-mermaid-bg
--split-preview-bg, --split-preview-meta, --split-preview-placeholder
```

---

הטבלה תעודכן בכל פעם שטוקן חדש נכנס לאחת הערכות. לצרכי עריכה, פתחו Issue קצר עם הפער והפנו אליו מה‑PR.
