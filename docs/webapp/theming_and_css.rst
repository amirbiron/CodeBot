:summary: ארכיטקטורת הצבעים, משתני ה-CSS, הגופן והאייקונים של האתר, והבדיקות שנדרשות לשימור חוויית הממשק בכל ערכות הנושא. מקור האמת לכל שינוי ב-CSS של ה-WebApp.

מערכת ערכות הנושא והטוקנים החדשה
=================================

.. contents::
   :depth: 2
   :local:

רקע ומוטיבציה
-------------

- בריפקטור האחרון הוסרו צבעים ייחודיים מקבצים כגון ``global_search.css`` והופיעו באגים של *black/white zebra*, איבוד גרדיאנטים ולבן מסנוור ב‑Live Preview.  
- עדכוני Theme נקודתיים בעבר חזרו לצבעים קשיחים (HEX/RGB) ולכן נשברו ב‑Classic/Ocean/Forest שנוספו מאוחר יותר.  
- מטרת המערכת החדשה: ריכוז כל המשתנים ב‑שלוש שכבות, צמצום FOUC (קביעת ``data-theme`` עוד לפני טעינת ה‑CSS), שימור נגישות וייחודיות, והגדרה ברורה של מה חייב Override בכל Theme.  
- ההנחיות כאן מחליפות קוד קשיח ותלויות מערכת הפעלה (``prefers-color-scheme``) ומייצרות תשתית אחת עבור Theme Builder, Split View, Collections, Markdown Viewer ועוד.  

שכבות משתנים וטעינת ``data-theme``
-----------------------------------

**Level 1 – Primitives (:root ב‑``webapp/templates/base.html``)**  
קבועים לכולם, ומרוכזים בבלוק ה‑``<style>`` שבתוך ``webapp/templates/base.html``, בכלל ה‑``:root`` הגלובלי — זה שפותח ב‑``--primary``. לכלל הזה יש בורר שני, השורש של ערכת מסמך (``MD_DOC_THEME_ROOT_SELECTOR``, :ref:`md-doc-theme`): הכרטיס "תצוגת Markdown" חוזר בו לברירות המחדל לפני שהמשתנים של ערכת המסמך דורסים אותן. לכן מה שאינו צבע — ``--ui-font-scale`` ו‑``--scrollbar-width`` — יושב ב‑``:root`` נפרד מיד אחריו, וחל רק על השורש. כאן מגדירים צבעי מותג (`--primary`, `--secondary`), צבעי מצב (`--success` וכו'), טוקני סכנה (`--danger-bg`, `--danger-border`, `--text-on-warning`), ערכי markdown (`--md-surface`, `--md-text`), הגדרות כפתור ברירת מחדל וערכי גלאס (`--glass*`). אין להשתמש ב‑HEX מחוץ לקטע זה.

.. note::

   **המיקום הזה אינו מה שתוכנן.** ``webapp/FEATURE_SUGGESTIONS/css_refactor_plan.md`` תכנן לרכז את הטוקנים בקובץ ייעודי בשם ``variables.css``, והמימוש הזריק אותם ישירות לתבנית. **הקובץ ההוא אינו קיים בריפו**, ואין קוד שמנסה לטעון אותו. העמוד הזה מתאר את מה שקיים בפועל.

**Level 2 – Semantic Tokens per Theme**  
בלוקים של ``:root[data-theme="..."]`` ב‑``webapp/templates/base.html`` קובעים רקעים (`--bg-*`), טקסט (`--text-*`), כרטיסים (`--card-*`), צבעי קוד, כפתורים (`--btn-primary-*`) וטוקנים ל‑Split View (`--split-preview-*`). הבלוקים הקיימים שם הם ``classic``, ``ocean``, ``rose-pine-dawn``, ``dark``, ``dim``, ``nebula`` ו‑``custom``. **ל‑High Contrast אין בלוק שם** — ראו את הסעיף הייעודי למטה. Dark/Dim/Nebula נשענים גם על ``static/css/dark-mode.css``, שמשתמש באותם ערכים גלובליים.

**Level 3 – Component Tokens**  
נוצר רק כשיש צורכי עיצוב ייחודיים: `--search-card-shadow` ב‑``global_search.css``, `--bookmarks-panel-bg` ב‑``bookmarks.css``, משפחת `--split-*` ב‑``split-view.css``. את ערכי ברירת המחדל מגדירים ברכיב עצמו, אך מומלץ להוסיף הפניה לטוקן סמנטי מ‑``base.html`` (או ל‑`:root[data-theme]`) כאשר הרכיב חוצה דפים, כדי למנוע חזרה לצבעים קשיחים.

**טעינת המערכת**  
``base.html`` קובע ``data-theme`` על `<html>` מתוך `localStorage` כבר ב‑`<head>` כדי למנוע FOUC, והטוקנים עצמם יושבים בבלוק ``<style>`` באותה תבנית. כך הם זמינים מיד, עוד לפני טעינת ``dark-mode.css`` / ``high-contrast.css`` / קבצים ייעודיים. Theme Wizard ו‑Theme Builder מזריקים Overrides דינמיים ל‑``<style id="user-custom-theme">`` (נוצר בעת שמירת Theme מותאם) ומגדירים `data-theme="custom"` או Override ל‑Theme קיים. על כל סקריפט שמשנה Theme לעדכן גם את ``localStorage`` באותה צורה. החריג הוא עמוד שקובע את הערכה של עצמו, והוא מסומן ב-``data-page-theme-mode`` על `<html>`: מי שמסנכרן את הערכה של האתר לא נוגע בו (היום — העורך הציבורי, :ref:`webapp-markdown-editor-theme`).

תרשים זרימת היררכיית טוקנים
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. mermaid::

   graph TD
       subgraph "Global Scope (base.html)"
           L1["<b>Level 1: Primitives</b><br/>:root<br/>--primary, --danger, --glass"]
           L2["<b>Level 2: Semantic Overrides</b><br/>:root[data-theme='...']<br/>--bg-app, --text-main, --card-bg"]
       end

       subgraph "Component Scope"
           L3_A["<b>Level 3: Global Search</b><br/>--search-highlight-bg"]
           L3_B["<b>Level 3: Split View</b><br/>--split-preview-bg"]
           L3_C["<b>Level 3: Markdown</b><br/>--md-surface"]
       end

       L4["<b>User Custom Theme</b><br/>style id='user-custom-theme'<br/>Dynamic User Overrides"]

       L1 --> L2
       L2 --> L3_A
       L2 --> L3_B
       L2 --> L3_C
       L3_A --> L4
       L3_B --> L4
       L3_C --> L4

       style L1 fill:#f9f9f9,stroke:#333,stroke-width:2px
       style L2 fill:#e1f5fe,stroke:#0277bd,stroke-width:2px
       style L4 fill:#fff3e0,stroke:#ff9800,stroke-width:2px,stroke-dasharray: 5 5

התרשים ממחיש את שרשרת ההורשה: מתחילים ב‑Primitives, עוברים לטוקנים סמנטיים לפי Theme, ממשיכים לטוקני רכיב ורק לבסוף ל‑Overrides דינמיים עבור Theme מותאם אישית.

טבלת טוקנים עיקריים
--------------------

הטבלה מציגה את הטוקנים שחובה למלא עבור כל Theme, השכבה האחראית והקובץ שבו מעדכנים.

.. list-table::
   :header-rows: 1
   :widths: 22 12 36 30

   * - טוקן
     - שכבה
     - תיאור
     - מיקום / Override חובה
   * - ``--primary`` / ``--secondary``
     - Level 1
     - צבעי מותג, משמשים גם לגרדיאנטים ו‑focus
     - ``webapp/templates/base.html`` — בלוק ה‑``<style>``: ``:root`` + ``:root[data-theme]``
   * - ``--bg-primary/secondary/tertiary``
     - Level 2
     - רקעים לגוף, למודלים ולכרטיסים
     - ``webapp/templates/base.html`` בתוך ``:root[data-theme]``; חובה בכל Theme (Ocean מקבל ערכי כחול ייעודיים)
   * - ``--text-primary/secondary/muted``
     - Level 2
     - משפחת צבעי טקסט לכל הרכיבים
     - ``webapp/templates/base.html`` (``:root[data-theme]``) + בדיקת ניגודיות ב‑High Contrast
   * - ``--card-bg`` / ``--card-border``
     - Level 2
     - כרטיסים, מודלים, dropdowns
     - ``webapp/templates/base.html`` (``:root[data-theme]``) + שימוש חוזר ב‑``static/css/dark-mode.css``
   * - ``--glass`` / ``--glass-border`` / ``--glass-hover``
     - Level 1
     - בסיס ל‑Glassmorphism navbar, badges, מודלים
     - ``webapp/templates/base.html`` (קטע ``:root``) + Overrides ב‑תמות בהירות
   * - ``--scrollbar-width``
     - Level 1
     - עובי פס הגלילה בכל האתר, אותו עובי בכל מכשיר — של הפס האנכי (``width``) ושל האופקי (``height``) בכלל הגלובלי ``::-webkit-scrollbar``. ערך בפיקסלים שלמים: כרומיום חותך עובי שבור כלפי מטה (נמדד בכרומיום 158, 12.12.2026)
     - ``webapp/templates/base.html`` (בלוק ``:root``)
   * - ``--btn-primary-bg`` / ``--btn-primary-color`` / ``--btn-primary-border`` / ``--btn-primary-shadow``
     - Level 2
     - כל כפתור ראשי, כולל מצבי hover (`--btn-primary-hover-*`)
     - ``webapp/templates/base.html`` (``:root[data-theme]``) + הרחבה עבור Classic/Ocean/Rose
   * - ``--danger-bg`` / ``--danger-border`` / ``--text-on-warning``
     - Level 1
     - שימשו לטיפול Banner Login, Inline Alerts, Sticky Notes
     - ``webapp/templates/base.html`` (קטע ``:root`` בלבד; אין Overrides לכל Theme)
   * - ``--md-surface`` / ``--md-text``
     - Level 1 + Level 2
     - משטח כהה גם בתמות בהירות, לעמודים שקוראים אותו (בונה הערכות, גלריית הערכות, אינדקס התיעוד לאדמין), ורקע התצוגה החיה במצבי קוד ו‑HTML. הנייר של מסמך Markdown אינו הוא — ראו ``--md-paper-*``
     - ``webapp/templates/base.html`` (ערך כהה ב‑``:root`` + Overrides ספציפיים ב‑Classic/Ocean)
   * - ``--md-paper-bg`` / ``--md-paper-text``
     - Level 3
     - הנייר של מסמך Markdown: הרקע והטקסט של ``#md-content`` בתצוגת המסמך, ושל כל אזור התצוגה החיה במצב Markdown. בערכה מותאמת או משותפת הוא נגזר מ‑``--bg-primary`` ו‑``--text-primary`` (``editor.background`` / ``editor.foreground`` בקובץ VS Code), ולכן אינו ברשימה הלבנה (``ALLOWED_VARIABLES_WHITELIST``) בכוונה: הערכה כבר קובעת אותו דרכם
     - ``webapp/static/css/md-content-colors.css`` (``:root`` לבן, ובלוקים לערכות הכהות ולמותאמת/משותפת)
   * - ``--split-tabs-selected-color`` / ``--split-preview-*`` / ``--split-error-*``
     - Level 3
     - רכיב Split View + Live Preview. ``--split-tabs-selected-bg`` / ``--split-tabs-selected-color`` מוגדרים רק בניגודיות גבוהה; בשאר הערכות הלשונית הנבחרת נגזרת מצבע הטקסט של שורת הכלים (בסעיף על Split View, למטה)
     - ``webapp/static/css/split-view.css`` (ברירת מחדל + בלוקים לכל Theme)
   * - ``--search-card-shadow`` / ``--search-highlight-*``
     - Level 3
     - UI החיפוש הגלובלי
     - ``webapp/static/css/global_search.css``
   * - ``--glass-badge`` / ``--bookmarks-panel-bg`` / ``--bookmark-*``
     - Level 3
     - רכיבי Bookmarks ו‑Glass Badges
     - ``bookmarks.css`` (כבר במצב מלא, שימרו על הפורמט)
   * - ``--split-preview-placeholder`` / ``--split-preview-meta``
     - Level 3
     - טקסט משני בתצוגת Markdown
     - ``split-view.css`` + קביעת ניגודיות
   * - ``--code-bg`` / ``--code-text`` / ``--code-border``
     - Level 2
     - CodeMirror, כרטיסי קוד, Split View
     - ``webapp/templates/base.html`` (``:root[data-theme]``) + קבצי Markdown (`markdown-enhanced.css`)
   * - ``--link-color``
     - Level 2
     - צבע הקישורים במסמך Markdown (``#md-content a`` ב‑``md-content-colors.css``, שחל גם בתצוגה החיה) ובתצוגה המקדימה של גלריית הערכות (``.preview-nav-links a``). בערכה מיובאת הוא ``textLink.foreground``. הריחוף במסמך קורא קודם ``--primary-hover`` (``textLink.activeForeground``), ובערכה שלא מצהירה עליו הקישור שומר על צבעו
     - ``webapp/templates/base.html`` (``:root`` + הבלוק של כל ערכה מובנית) + ``static/css/high-contrast.css``. ``tests/test_md_preview_link_color.py`` דורש הצהרה בכל ערכה שבוחר הערכות מציע
   * - ``--collections-link-override``
     - Level 3
     - שמות הקבצים בכרטיס אוסף ובשולחן העבודה. ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל — כך ערכה בודדת דורסת אותו לעצמה בלי להשפיע על אחרות
     - ``webapp/static/css/collections.css`` (וו דריסה לערכות מיובאות)
   * - ``--search-suggestion-text-override``
     - Level 3
     - הטקסט בהצעות ההשלמה של החיפוש הגלובלי. אותו מבנה בדיוק: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/global_search.css`` (וו דריסה לערכות מיובאות)
   * - ``--in-file-search-hit-bg`` / ``--in-file-search-hit-active-bg`` / ``--in-file-search-hit-text`` / ``--in-file-search-hit-halo``
     - Level 3
     - ההתאמות של החיפוש בתוך קובץ בתצוגה המרונדרת של דפדפן הריפו (:ref:`code-browser-rendered-search`): צהוב וטקסט שחור כמו שאר הדגשות החיפוש בדפדפן הריפו, והפעילה כתומה. אותו ערך בכל הערכות, ולכן **לא** ברשימה הלבנה. **הטבעת של הפעילה בשני צבעים בכוונה** — שחורה (``-text``) צמודה ולבנה (``-halo``) סביבה: אין צבע אחד שבולט על הרקע של התצוגה בכל ערכה (``--accent-blue`` נמדד 1.58:1 ב-rose-pine-dawn, ושחור 1.12:1 ב-high-contrast), ולכל רקע אחד משני הצבעים עומד ב-3:1 לפחות. ``test_the_active_ring_stands_out_in_every_theme`` מודד את זה בכל ערכה
     - ``webapp/static/css/repo-browser.css`` (הפלטה שב-``:root``)
   * - ``--first-steps-done`` / ``--first-steps-track`` / ``--first-steps-item-bg`` / ``--first-steps-item-border`` / ``--first-steps-muted-opacity``
     - Level 3
     - הצ'קליסט "צעדים ראשונים" בדשבורד (:ref:`webapp-first-steps`): הוי, מילוי פס ההתקדמות והפס של הצעד הבא, המסלול של הפס, והרקע והמסגרת של כל צעד. נגזרים מ-``--success``, ``--glass-hover``, ``--glass`` ו-``--glass-border`` של הערכה, ולכן **לא** ברשימה הלבנה. ל-High Contrast בלוק משלו: צהוב, שחור ולבן, ובלי שקיפות
     - ``webapp/templates/dashboard.html`` (בלוק ה-``<style>`` של הדשבורד: ``:root`` ו-``:root[data-theme="high-contrast"]``)
   * - ``--agent-dialog-ink`` / ``--agent-dialog-paper`` / ``--agent-dialog-soft`` / ``--agent-dialog-line`` / ``--agent-dialog-muted``
     - Level 3
     - החלון של הסוכן (:ref:`agent-dialog`) — "סכם את המסמך" ו"תעשה סדר": הדיו, הנייר, רקע של שבב, קווים וטקסט משני. כולם נגזרים מ-``--md-paper-bg`` ומ-``--md-paper-text`` (``color-mix``), כי שני החלונות נפתחים מעל מסמך Markdown ונראים כמו הנייר שלו, ולכן הם עוקבים אחרי כל ערכה ו**לא** ברשימה הלבנה. ``test_the_text_on_the_paper_reads_in_every_theme`` מודד את הניגודיות של "סכם" בכל ערכה של ``BUILTIN_THEMES`` (``services/shared_theme_service.py``); "תעשה סדר" מוצג רק בערכות של העורך הציבורי, הכהה והבהירה, ונמדד בשתיהן (``test_every_text_is_readable_on_its_background``)
     - ``webapp/static/css/agent-dialog.css`` (על ``.agent-surface``: החלונות, וההודעה עם "שחזר")
   * - ``--editor-tidy-accent``
     - Level 3
     - הירוק של "תעשה סדר" בעורך הציבורי (:ref:`webapp-markdown-editor-tidy`): האייקון ליד הכותרת, הנקודות של "מסדר", והאייקון, הרקע והמסגרת של הכפתור בסרגל. זה ``--link-color`` של הערכה, ובערכה שלא מצהירה עליו — ``--primary``, כמו הקישורים במסמך. לא ברשימה הלבנה
     - ``webapp/static/css/editor-tidy.css``
   * - ``--repo-md-code-block-bg-override`` / ``--repo-md-code-block-border-override``
     - Level 3
     - הרקע והגבול של בלוקי הקוד בתצוגת ה-Markdown של דפדפן הריפו. אותו מבנה: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/markdown-preview.css`` (וו דריסה לערכות מיובאות)
   * - ``--btn-primary-text-override``
     - Level 3
     - הטקסט של כפתור primary בכל מקום שבו ערכה מיובאת או משותפת צובעת אותו ב-``--primary``: כפתור שהוא קישור, "ערוך" ו"העתק קוד" בעמוד הקובץ, ומצבי פוקוס ולחיצה. אותו מבנה: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/dark-mode.css``, ``webapp/templates/base.html`` (``primary-btn-states-custom-type``), ``webapp/templates/view_file.html`` (וו דריסה לערכות מיובאות)
   * - ``--form-field-border-override`` / ``--form-field-bg-override`` / ``--form-field-focus-border-override`` / ``--timeline-block-bg-override`` / ``--timeline-item-border-override`` / ``--timeline-badge-text-override`` / ``--status-pill-text-override`` / ``--md-search-capsule-border-override`` / ``--workspace-btn-bg-override`` / ``--workspace-btn-border-override`` / ``--editor-btn-text-override`` / ``--editor-btn-bg-override`` / ``--editor-btn-border-override`` / ``--editor-btn-hover-bg-override`` / ``--editor-switch-btn-bg-override`` / ``--editor-switch-btn-hover-bg-override`` / ``--code-toolbar-bg-override`` / ``--code-toolbar-border-override`` / ``--code-toolbar-hover-bg-override`` / ``--code-toolbar-text-override`` / ``--code-search-capsule-bg-override`` / ``--code-search-capsule-focus-border-override`` / ``--file-meta-item-bg-override`` / ``--nested-card-bg-override``
     - Level 3
     - רכיבים שצבועים בצבעים קבועים לרקע כהה, ולכן לא נראים בערכה מיובאת בהירה: השדות בעמודי העריכה וההעלאה ושדות הסינון בעמוד הקבצים, הבלוקים, התגים והבאדג' של הפוש בדשבורד, הגבול של שורת החיפוש בתצוגת ה-Markdown ובתצוגת הקוד, "שולחן עבודה" בעמוד הקבצים, הכפתורים שמעל העורך, סרגל החיפוש ומלבני הפרטים בתצוגת הקוד, והשדות והכרטיסים שבתוך כרטיס בעמוד ההגדרות. אותו מבנה: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/file-editor.css``, ``webapp/templates/files.html``, ``webapp/templates/dashboard.html``, ``webapp/templates/md_preview.html``, ``webapp/templates/base.html``, ``webapp/static/css/codemirror-custom.css``, ``webapp/static/css/markdown-toolbar.css``, ``webapp/templates/view_file.html``, ``webapp/templates/settings.html``, ``webapp/templates/settings_push_debug.html`` (ווי דריסה לערכות מיובאות)
   * - ``--md-heading-color-override`` / ``--md-subheading-color-override`` / ``--md-strong-color-override`` / ``--md-inline-code-color-override`` / ``--md-blockquote-border-override``
     - Level 3
     - צבעי המסמך בתצוגת ה-Markdown ובתצוגה החיה: כותרות H1–H2, כותרות H3–H6, הדגשה, קוד בשורה ופס הציטוט. לתצוגה המרונדרת של VS Code אין מפתח לכותרות ולהדגשה, ולכן ערכה בודדת מצהירה עליהם בבלוק ``variables``. אותו מבנה: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/md-content-colors.css`` (ווי דריסה לערכות מיובאות)
   * - ``--file-name-color-override`` / ``--file-description-color-override`` / ``--file-card-meta-color-override``
     - Level 3
     - שם הקובץ, בכרטיס הקובץ בעמוד הקבצים ובראש תצוגת הקוד, ה-Markdown וה-HTML; התיאור, בכרטיס ובתצוגת הקוד; והשורות, הגודל והתאריכים בכרטיס. נקראים על ``.file-name-text``, ``.file-description-text`` ו-``.file-card-meta``. אותו מבנה: ברשימה הלבנה, ובכוונה **ללא** ערך ברירת מחדל
     - ``webapp/static/css/dark-mode.css`` (ווי דריסה לערכות מיובאות)

רשימת הטוקנים המורחבת זמינה בקובץ ``webapp/FEATURE_SUGGESTIONS/css_refactor_plan.md`` ובטבלת הפלטות ``webapp/FEATURE_SUGGESTIONS/webapp_theme_palettes.md``.

מפת ערכות הנושא (Theme Reference)
----------------------------------

.. list-table::
   :header-rows: 1
   :widths: 18 12 20 50

   * - ערכה
     - ``data-theme``
     - בסיס צבע
     - הערות / טוקנים ייחודיים
   * - Dark
     - ``dark``
     - אפור/סגול כהה
     - משמש כברירת מחדל עם ``localStorage``; חופף ל‑``dark-mode.css``
   * - Dim
     - ``dim``
     - רך יותר מדארק
     - אותם טוקנים כמו Dark עם ניגודיות נמוכה יותר
   * - Nebula
     - ``nebula``
     - כחול‑סגול קוסמי
     - ``--glass`` סגלגל, ``--btn-primary`` משתמש ב‑`color-mix`
   * - Classic
     - ``classic``
     - גרדיאנט סגול‑כחול
     - ``--btn-primary-*`` לבן, ``--md-surface`` כהה גם בערכת אור
   * - Ocean
     - ``ocean``
     - כחול עמוק
     - כל טוקן רקע/טקסט מוגדר ידנית; Split View מקבל ``--split-codehilite`` כחול
   * - Rose Pine Dawn
     - ``rose-pine-dawn``
     - ורוד‑שמנת
     - ערכת אור מלאה עם ``color-mix`` לכפתורים ו‑Split View בגווני חמרה
   * - High Contrast
     - ``high-contrast``
     - שחור/לבן/צהוב
     - **אין לה בלוק ב‑**\ ``base.html``. הטוקנים מוגדרים ב‑``static/css/high-contrast.css`` ומושלמים ברמת הרכיב בשישה קבצים נוספים — ראו את ההערה מתחת לטבלה. אין גרדיאנטים

.. figure:: ../images/theme-classic-preview.svg
   :alt: סקיצה של ערכת Classic
   :width: 640px

   ערכת Classic מציגה כפתור ראשי לבן, רקע גרדיאנטי, ומסמך Markdown — בתצוגת המסמך ובתצוגה החיה — על נייר לבן (``--md-paper-bg``).

.. figure:: ../images/theme-high-contrast-preview.svg
   :alt: סקיצה של ערכת High Contrast
   :width: 640px

   ערכת High Contrast משתמשת רק בשחור, לבן וצהוב לפי WCAG 2.1 AA. כל שינוי חייב לשמור על יחס ניגודיות 4.5:1 לטקסט רגיל.

.. note::

   **High Contrast מתנהגת אחרת מכל שאר הערכות, וזה משפיע ישירות על כל רכיב חדש.**

   ``base.html`` **אינו** מגדיר לה טוקנים. ``static/css/high-contrast.css`` (נטען גלובלית) מגדיר בבלוק ``:root[data-theme="high-contrast"]`` רק את הטוקנים ``--primary``, ``--secondary``, ``--glass``, ``--glass-border``, ``--md-surface``, ``--md-text`` ו‑``--link-color`` — ואת השאר משלימים ברמת הרכיב: ``bookmarks.css``, ``collections.css``, ``global_search.css``, ``lang-badge.css``, ``markdown-enhanced.css`` ו‑``split-view.css``.

   **המשמעות המעשית:** ``--card-bg``, ``--card-border`` ו‑``--text-primary`` **אינם מוגדרים** בערכה הזו. רכיב שנשען עליהם מקבל את ה‑fallback שלו, ובעמוד שאינו טוען אחד מששת הקבצים לעיל התוצאה עלולה להיות בלתי קריאה — למשל כרטיס לבן עם גבול לבן. רכיב חדש שאמור לעבוד ב‑High Contrast צריך בלוק ``:root[data-theme="high-contrast"]`` משלו, בדיוק כפי שששת הקבצים האלה עושים.

Markdown Viewer ו‑Split View
----------------------------

- **הנייר והדיו של מסמך Markdown — עותק אחד, לתצוגת המסמך ולתצוגה החיה.** הצבעים של המסמך יושבים ב‑``webapp/static/css/md-content-colors.css``: הנייר (``--md-paper-bg`` ו‑``--md-paper-text`` על ``:root``), הטוקנים של כל ערכה על ``#md-content`` (קוד בשורה, בלוק קוד וצבעי התחביר, ציטוט, טבלה, סימון, Mermaid), והכללים שצובעים בהם את מה ש‑markdown-it מייצר, כולל הקישורים. ``md_preview.html`` טוען אותו בראש ``extra_css``, ו‑``_live_preview_styles.html`` טוען אותו בעמודי העריכה וההעלאה ובעורך הציבורי (:doc:`/webapp/markdown-editor`). במצב Markdown, ``setMarkdownContext`` ב‑``live-preview.js`` נותן ל‑canvas את ``id="md-content"`` — ולכן אותם כללים חלים עליו — ולמכל ``data-mode="markdown"``, שבו ``split-view.css`` צובע את כל אזור התצוגה בנייר. הפריסה של אותם אלמנטים משותפת באותה דרך, ב‑``md-content-layout.css`` (בבולט על הפריסה, בהמשך). ב‑``md_preview.html`` נשאר מה שרק תצוגת המסמך בונה או מציגה, וההערה בראש ``md-content-layout.css`` מפרטת מה. **למה עד אוקטובר 2026 התצוגה החיה הייתה כהה בכל ערכה:** ‏PR 2015 הציב על המכל ``data-theme="dark"``, וזה הכניס לתצוגה את כללי הטקסט של הערכות הכהות ב‑``dark-mode.css`` עם צבעי הטקסט של העמוד — ב‑Classic וב‑Ocean לבן — ו‑PR 2087 פתר את הלבן‑על‑לבן ברקע כהה קבוע (``--md-surface``). התווית הוסרה, והצבעים של המסמך משותפים: בלי זה, על נייר לבן הדיו של התצוגה החיה לא היה קריא (המדידה ב‑:doc:`/whats-new/2026-10`, 2026-10-31). ``tests/test_live_preview_paper_browser.py`` משווה בדפדפן את התצוגה החיה לתצוגת המסמך בכל ערכה, כולל ערכה מיובאת בהירה.
- **ערכת מסמך.** כרטיס "תצוגת Markdown" יכול לקבל ערכה מותאמת או ציבורית משלו, בזמן שהממשק בערכה אחרת (:ref:`md-doc-theme`). בלוק משתנים של ערכה מותאמת שמוצהר על ``:root`` ונגזר ממשתנים אחרים — כמו הנייר ב‑``md-content-colors.css`` — חל גם על השורש של ערכת המסמך (``MD_DOC_THEME_ROOT_SELECTOR``), אחרת הכרטיס יורש אותו כצבע הסופי של ערכת הממשק. בלוק כזה שנוסף בעתיד צריך את אותו בורר; ``tests/test_md_doc_theme_browser.py`` משווה את הכרטיס לעמוד שבו ערכת המסמך היא ערכת הממשק, ונכשל אם משהו נשאר מערכת הממשק.
- ``--md-surface`` ו‑``--md-text`` נשארים כהים גם בערכות בהירות, ואסור לרוקן אותם ב‑`:root`: בונה הערכות, גלריית הערכות ואינדקס התיעוד לאדמין קוראים אותם, והתצוגה החיה צובעת בהם את הרקע במצבי קוד ו‑HTML (``--split-preview-bg``).
- כפתור "רקע לבן" ב‑``md_preview.html`` פשוט מסיר מחלקות ``bg-sepia/light/medium/dark``. השתמשו בטוקנים כשהדבר מתאפשר, אך שמרו על Presets לפי `COLORS` בסקריפט – אלו חריגים שהוגדרו בכוונה.
- Live Preview (`split-view.css`) משתמש ב‑``--split-preview-*`` למסגרת, לשורות הסטטוס ולמצבי קוד ו‑HTML; במצב Markdown הוא על הנייר של המסמך (ראו למעלה). בורר הרקע (``bg-sepia`` ודומיו) קיים רק בתצוגת המסמך, ולכן מי שבחר בו רואה תצוגה חיה בנייר של הערכה. הוספת preset חדש, או הבאת הבורר לתצוגה החיה, מחייבת:
  1. הוספת המחלקה בקובץ התבנית.
  2. יצירת טוקן חדש ברמת Level 3 (``--split-sepia-bg``) אם נדרש.
  3. בדיקות ניגודיות ב‑High Contrast.
- **הפריסה של מסמך Markdown — עותק אחד, לתצוגת המסמך ולתצוגה החיה.** ריווח, כותרות, רשימות, ציטוט, טבלאות, תמונות, קוד בשורה ובלוק הקוד עם פס הכותרת שלו יושבים ב‑``webapp/static/css/md-content-layout.css``, שנטען באותם שני מקומות כמו ``md-content-colors.css`` ועובד באותה דרך: הכללים כתובים על ``#md-content``, וה‑canvas של התצוגה החיה מקבל את המזהה הזה במצב Markdown. בורר המזהה הוא גם מה שגובר על כלל האיפוס ``*`` שבבלוק ה‑``<style>`` של ``base.html``, שמוחק את ה‑margin וה‑padding — בלי זה ציטוט נראה כמו פסקה רגילה, ורשימה בלי תבליטים. ובאותה ספציפיות הכללים האלה גוברים גם על כללים של קבצים אחרים שחלים על אותם אלמנטים, למשל של האדמוניציות ב‑``markdown-enhanced.css``: הריווח מעל הפסקה הראשונה באדמוניציה הוא של ``#md-content p`` ולא של ``.admonition-content > *:first-child``, בשתי התצוגות. **למה עד אוקטובר 2026 התצוגה החיה נראתה אחרת מהמסמך:** הכללים ישבו ב‑``<style>`` של ``md_preview.html``, שאינו נטען בעמודי העריכה, ול‑``split-view.css`` היה בלוק תוכן משלו, עטוף ב‑``:where()``. שני העותקים נסחפו: בתצוגה החיה קוד בשורה קיבל ``word-break: break-word``, ובטבלה עמודה עם קוד בשורה נשברה כל אות או שתיים, בזמן שבתצוגת המסמך אותו קוד נשאר בשורה אחת והטבלה נגללת לרוחב; ובלוק קוד נראה שם כמו בדפדפן הריפו. הבלוק נמחק מ‑``split-view.css``, יחד עם הטוקנים ``--split-preview-code-bg`` ו‑``--split-preview-code-text`` שרק הוא קרא. ``tests/test_live_preview_paper_browser.py`` משווה בדפדפן, בכל ערכה, את הצבעים ואת הפריסה של האלמנטים שברשימת ``SELECTORS`` שבו בין התצוגה החיה לתצוגת המסמך, ובודק שקוד בשורה בתוך תא בטבלה נשאר בשורה אחת. ``tests/test_live_preview_blockquote_browser.py`` מודד את הפריסה בשני העמודים, בכל ערכה שברשימת ``THEMES`` שבו.
- **עמודת הקריאה — רוחב, ריווח וקוד בשורה מקובץ אחד, למצב הקריאה ולתצוגת המסמך.** ``webapp/static/css/md-reading-tokens.css`` מצהיר על ``:root`` על ``--md-reading-column-max`` (הרוחב המרבי של הנייר), ``--md-reading-line-height`` (הריווח בין השורות), ו‑``--md-inline-code-pad-block`` / ``--md-inline-code-pad-inline`` (הריפוד של קוד בשורה). ``reader.css`` של מצב הקריאה קורא את כולם, ו‑``md-content-layout.css`` קורא את הריווח ואת הריפוד — ולכן הם חלים גם על התצוגה החיה, שנראית כמו המסמך בכוונה (הבולט הקודם). הרוחב המרבי חל רק בתצוגת המסמך: הכלל של ``#md-content`` ב‑``md_preview.html`` ממרכז את הנייר בכרטיס "תצוגת Markdown", ושורת הכותרת, החיפוש והכפתורים נשארים ברוחב המלא. המסגרת משני צידי העמודה היא הכרטיס עצמו, בלי צבע משלה, ולכן כל ערכה, גם מיובאת, קובעת איך היא נראית; בערכה שבה הכרטיס והנייר כמעט באותו גוון היא פשוט שוליים ריקים. בכרטיס שצר מהעמודה (טאבלט לאורך, טלפון) הנייר חורג מעט מהכרטיס מכל צד, ``--md-paper-bleed``, כמו לפני העמודה: נוסחה אחת ב‑``max()`` מכסה את כל הרוחבים, בלי נקודת שבירה. התצוגה החיה אינה מקבלת עמודה, כי היא ממילא חצי מסך. כל תבנית שטוענת את ``md-content-layout.css`` או את ``reader.css`` טוענת את קובץ הערכים לפניו: בלעדיו ה‑``var()`` אינו נפתר, והתכונה מתנהגת בשקט כאילו לא נכתבה. ``tests/test_md_reading_tokens.py`` בודק את זה, ושאין באף צרכן עותק מוקלד של הערכים; ``tests/test_md_reading_column_browser.py`` מודד בדפדפן את העמודה, את הריווח ואת הקוד בשורה בשני העמודים. **למה עד דצמבר 2026 הקריאה בתצוגת המסמך הייתה פחות נוחה:** הנייר נמתח מקצה לקצה בריווח ``normal`` של הדפדפן, והקופסאות של קוד בשורה בשתי שורות סמוכות עלו זו על זו — ריפוד אנכי על אלמנט שבתוך שורה אינו מגדיל את גובה השורה (CSS 2.2, סעיף 10.6.1).
- **בלוק קוד — אותו בלוק בשתי התצוגות, והתלויות שעמודי העריכה מספקים לו.** ``webapp/static/js/md-code-blocks.js`` (``window.MdCodeBlocks.enhance``) עוטף כל ``pre`` ב‑``div.code-block`` ומוסיף מעליו פס כותרת (``.md-code-header``) עם שם השפה (``.md-code-lang``) וכפתור העתקה (``.md-copy-btn``), שהאייקונים שלו SVG בתוך הכפתור. ``md_preview.html`` קורא לו אחרי רינדור ה‑Mermaid, והתצוגה החיה קוראת לו מ‑``MarkdownLiveRenderer.enhance`` ב‑``live-preview.js``, כשהאפשרות ``documentCodeBlocks`` דלוקה, באותו סדר. רק ``LivePreviewController`` מדליק אותה: ``MarkdownLiveRenderer.enhance`` משמש גם את התצוגה המרונדרת בדפדפן הריפו ואת הכרטיסים המרונדרים בחיפוש הגלובלי (של "תיעוד" ושל קבצי Markdown), ושם נשאר הכפתור הקטן בפינת ה‑``pre`` (``.code-copy-btn`` עם ``bi-clipboard``), שמעוצב ב‑``markdown-preview.css``. כשהאפשרות דלוקה, ``highlightBlocks`` רק מדגיש ואינו בונה את הכפתור הקטן. עד אוקטובר 2026 הבלוק נבנה בתוך ``md_preview.html`` (``addCopyButtons``), והתצוגה החיה הציגה את הכפתור הקטן, כמו בדפדפן הריפו. את התלויות העמוד צריך לספק, ובעמוד העריכה, בעמוד ההעלאה ובעורך הציבורי הן מגיעות משני partials, ``_live_preview_styles.html`` ו‑``_live_preview_scripts.html``, ולא מרשימה שכל עמוד מחזיק לעצמו: שתי הרשימות שהיו שם חסרו את אותם דברים, בלי שום שגיאה — הקוד נראה כמו טקסט רגיל בגופן מונו, בלי צבעים, והכפתור יצא ריבוע ריק מתחת לקוד. התלויות: ``utils/safe-highlight.js`` (``highlightBlocks`` מדגיש רק דרך ``window.SafeHighlight``, ורק בשפה שכתובה בבלוק: בלוק בלי תג, או עם שם שהספרייה לא מכירה, מוצג בלי צבעים), ``md-code-blocks.js`` לפני ``live-preview.js`` (בלעדיו התצוגה החיה כותבת אזהרה לקונסול, והבלוק נשאר בלי מסגרת ובלי כפתור), ו‑``md-content-colors.css`` עם ``md-content-layout.css``. האייקונים של Bootstrap כבר לא נטענים בעמודים האלה: הם שימשו בתצוגה החיה רק את הכפתור הקטן. ``tests/sticky-notes-target.test.js`` בודק שכל עמוד שטוען את ``live-preview.js`` מספק את ההדגשה (אחרי פתרון ה‑``{% include %}``); שעמוד עם ``#livePreviewRoot`` טוען את ``md-code-blocks.js`` לפני ``live-preview.js``, ועמוד אחר שטוען את ``live-preview.js`` טוען את האייקונים; שכל עמוד עם ``#livePreviewRoot`` כולל את שני ה‑partials; ושתצוגת המסמך בונה את הבלוק מ‑``md-code-blocks.js`` ולא מעותק בתבנית. צבעי התחביר הם של המסמך: ``#md-content .hljs-*`` ב‑``md-content-colors.css`` קוראים את ``--hljs-*`` של כל ערכה, וגוברים בספציפיות על הצבעים של הבאנדל (``md_preview.bundle.css``, הערכה github-dark-dimmed של highlight.js); ערכה מיובאת מקבלת את צבעי התחביר שלה מה‑``syntax_css`` שלה, כמו בתצוגת המסמך — וגם ערכה ציבורית שפורסמה ממנה, כי הפרסום שומר את כל הקבוצות של ה‑``syntax_css`` (:ref:`shared-theme-syntax-css`). גם הרקע והמסגרת של הבלוק, של פס הכותרת ושל הכפתור הם הטוקנים של המסמך (``--md-code-*``). הבלוק כולו כתוב משמאל לימין (``direction: ltr`` על ``#md-content .code-block``), ולכן הכפתור בצד ימין של הפס גם בבלוק עברי, שרק ה‑``pre`` שלו מקבל ``rtl-code``. שורה ארוכה נגללת לרוחב בתוך הבלוק, מתחת לפס, והפס והכפתור לא זזים איתה. ``tests/test_live_preview_blockquote_browser.py`` מודד את הבלוק, את פס הכותרת ואת הכפתור בשני העמודים, בכל ערכה שברשימת ``THEMES`` שבו.
- **הקישורים במסמך, ובפרט ב‑High Contrast.** הכללים של ``#md-content a`` ב‑``md-content-colors.css`` — שחלים גם בתצוגה החיה — קוראים את ``--link-color`` (ראו בטבלת הטוקנים), וקו ה‑``::after`` שמתרחב בריחוף צבוע ב‑``currentColor``, כלומר בצבע הקישור. ב‑High Contrast זה לא מספיק: ``[data-theme="high-contrast"] a``, ``a:hover`` ו‑``a:focus`` ב‑``high-contrast.css`` הם ``!important``, בצבע שנבחר לרקע השחור של הערכה, והדף של המסמך נשאר לבן גם בה — כך שהכללים הרגילים הפסידו והקישור כמעט לא נראה. לכן ל‑``[data-theme="high-contrast"] #md-content a`` יש כלל ``!important`` משלו, עם קו תחתון. בין שתי הצהרות ``!important`` מכריעה הספציפיות, ובורר המזהה גובר על שלושתם, גם בריחוף ובפוקוס — אותו מנגנון של הקישורים בפתקים (ראו בהמשך). הכלל יושב ב‑``md-content-colors.css`` ולא ב‑``high-contrast.css``: ``tests/test_sticky_notes_link_color.py`` מתייחס לכל כלל ``a`` בקובץ ההוא ככלל שחל על כל העמוד, גם על הפתקים, שאינם בתוך ``#md-content``. ``tests/test_md_preview_link_color.py`` גוזר את היריבים מקבצי הערכות.
- **המסגרת של ה‑Split View, פס הגלילה של התצוגה והצ'קליסט — משותפים לכל עמודי העורך.** (1) הריפוד של הנייר בתצוגה, ``--split-preview-pad``, יושב בתוך הגולל (``.split-preview-canvas``) ובשורות שמתחתיו, ולא על המכל, ולכן פס הגלילה צמוד לקצה הנייר; ``file-editor.css`` מקטין את הטוקן בנייד, ואינו מגדיר ריפוד משלו. (2) ל‑``.split-view`` יש ``user-select: none``, ולעורך ולתצוגה ``user-select: text``: כשנוגעים באזור בלי טקסט, Chrome מציב את הסמן בטקסט הקרוב לנקודה, ונגיעה במסגרת שמימין לעורך הכניסה את הסמן לעורך — ובנייד פתחה מקלדת (``tests/test_edit_page_frame_browser.py``). אותו כלל חל גם על המכלים שמחוץ ל-Split View: כל מי שמכיל אותו הוא מסגרת (``user-select: none``), וכל אח שלו הוא תוכן (``user-select: text``, בתוך ``:where``, כדי שלא יגבר על רכיב שקבע לעצמו ``none``). טקסט חדש שנכתב ישירות בתוך מכל כזה, ולא באלמנט משלו, לא יהיה ניתן לסימון. המנגנון השני, אצבע רחבה, נחסם ב-JavaScript (:doc:`/webapp/editor`). (3) האלמנט הראשון במסמך בלי ``margin`` עליון (``#md-content > :first-child`` ב‑``md-content-layout.css``), בשתי התצוגות. (4) הצ'קבוקס של פריט משימה מעוצב ב‑``md-content-layout.css`` (``#md-content .task-list-item-checkbox``), בשתי התצוגות; עד אוקטובר 2026 העיצוב ישב ב‑``md_preview.html``, והתצוגה החיה גם סימנה כל צ'קבוקס ``disabled``, ולכן הוא יצא אפור ולא לחיץ. בתצוגה החיה לחיצה עליו משנה את ``[ ]`` / ``[x]`` בשורה שלו בעורך (``handleTaskToggle`` ב‑``live-preview.js``): כל פריט משימה מסומן בשורת המקור שלו (``data-source-line``, מ‑``md-source-lines-plugin.js`` — ראו את הבולט על הגלילה המסונכרנת, למטה), דרך מפת השורות של ``MdAnchors.extractExplicitAnchors`` — שורה שכולה עוגנים מוסרת לפני הפענוח, ובלי המפה הלחיצה הייתה מסמנת את השורה שמעל. לפני הכתיבה הבקר בודק שהטקסט בעורך הוא זה שהתצוגה רונדרה ממנו, ושהשורה עדיין משימה; אחרת הוא לא כותב, ומרנדר מחדש. בדפדפן הריפו ובכרטיסים המרונדרים בחיפוש הגלובלי, שאין בהם טקסט לשנות, הצ'קבוקס נשאר ``disabled`` (האפשרות ``interactiveTasks`` של ``MarkdownLiveRenderer.enhance``). בתצוגת המסמך הסימון נשמר בדפדפן ולא בקובץ, כמו קודם.
- **הפסים שסביב העורך והתצוגה — צרים בעריכה ובהעלאה, מרוחב של טאבלט.** מ-769px הריפוד הצמוד לעורך ולתצוגה והריפוד של הכרטיס הם חצי ממה שהם בשאר המקומות, ומה שירד מהם יורד גם מהשטח שמחוץ לכרטיס: שוליים שליליים, והכרטיס מתרחב בהתאם (``.main-content .glass-card--file-form`` ב-``file-editor.css``; הכרעת המשתמש, 27.12.2026). **769 ולא 768:** ברוחב 768 בדיוק הריפוד של ``.container`` קטן מהשוליים השליליים, והכרטיס היה נחתך. העורך הציבורי והטלפון לא השתנו (לעורך הציבורי כלל רוחב משלו: :doc:`/webapp/markdown-editor`). ``test_the_strips_around_the_editor_are_narrow_from_a_tablet_up`` מודד בשמונה רוחבים, משני צידי הגבול.
- **קו הפרדה וכותרות — בשתי התצוגות.** ``---`` הוא קו של פיקסל אחד (``#md-content hr`` ב‑``md-content-layout.css``: גובה, ``border: 0`` ומרווח), בצבע הדיו של הנייר בשקיפות (``color-mix`` של ``--md-paper-text`` ב‑``md-content-colors.css``), כך שהוא עוקב אחרי כל ערכה בלי צבע משלו. עד אוקטובר 2026 לא היה לו כלל, והדפדפן צייר קו "בולט" אפור, שעל נייר כהה נראה כמו פס לבן. ול‑``h1`` ול‑``h2`` אין יותר קו תחתון: הוא היה בסגנון GitHub, בצבע אפור‑בהיר קבוע שלא עקב אחרי הערכה. ``tests/test_live_preview_paper_browser.py`` משווה את הקו בין שתי התצוגות, ובודק אותו בתצוגת המסמך בכל ערכה.
- **המקרא של תרשים עוגה ב‑Mermaid — אותו כלל בשלושה גיליונות.** ``svg[aria-roledescription="pie"] .legend text`` (``direction: rtl`` ו‑``text-anchor: end``) יושב ב‑``md-content-layout.css`` (תצוגת המסמך והתצוגה החיה), ב‑``markdown-preview.css`` (דפדפן הריפו) וב‑``export/_editor_export_styles.css`` (הקובץ המיוצא וקישורי השיתוף), כי כל משטח טוען גיליון אחר. הוא לא נוגע בצבעים ולא בטוקנים: Mermaid תולה את התווית בנקודה שמימין לריבוע הצבע, בלי ``text-anchor`` (כלומר ``start``), ובעמוד מימין לשמאל היא נמשכה שמאלה, על הריבוע ולתוך העוגה. הכלל לא תלוי במכל של התרשים, ולכן הוא כתוב בלי ``#md-content``. ההסבר המלא — בהערה שמעל הכלל ב‑``md-content-layout.css``. ``tests/test_mermaid_pie_legend_rule.py`` (רץ ב‑CI) מוודא שהכלל זהה בשלושת הגיליונות ושהבאנדל עדיין מצייר את המקרא כמו שהכלל מניח, ו‑``tests/test_mermaid_pie_legend_browser.py`` מודד את המקרא בדפדפן בכל משטח.
- **הלשוניות "עורך" / "תצוגה חיה" בטלפון — סימון שלא בוחר צבע.** עד 767px העורך והתצוגה מוצגים אחד בכל פעם, עם לשוניות (``.split-tabs`` ב‑``split-view.css``), ורק כשהתצוגה דלוקה (``.split-view.is-active``): כשהיא כבויה יש רק עורך. הלשונית הנבחרת בצבע הטקסט של שורת הכלים (``inherit``), שכל ערכה כבר קבעה כקריא על הרקע שלה, מודגשת, עם קו תחתון באותו צבע — ולכן הקו נראה בכל מקום שבו הטקסט נקרא — ועם רקע של אותו צבע בעוצמה נמוכה (``color-mix`` עם ``currentColor``). הלא נבחרת באותו צבע, בלי קו, בלי רקע ובלי דהייה. ככה זה עובד גם בערכה מיובאת, בלי טוקן חדש. ניגודיות גבוהה קובעת ``--split-tabs-selected-bg`` / ``--split-tabs-selected-color`` (לבן, ושחור עליו), וכלל עם ``!important`` גובר בה על הצבעים ש‑``high-contrast.css`` נותן לכל ``button`` — עד נובמבר 2026 שתי הלשוניות נראו שם אותו דבר. **למה כך (נמדד ב‑2026-11-04, בדגימת פיקסלים):** עד אז הנבחרת קיבלה את צבע הטקסט של התצוגה החיה, כמעט לבן, ובערכה בהירה כמעט נעלמה (ניגודיות 1.42 ב‑Rose Pine Dawn). קו בצבע ``--primary`` נבלע ב‑Classic וב‑Forest (ניגודיות 1.0 מול הרקע של הלשונית), ודהייה של הלא נבחרת הורידה אותה מתחת ל‑4.5 בארבע ערכות שהיו מעליו. הערכים וההסבר בהערה שמעל הכלל ב‑``split-view.css``; ``test_on_a_phone_the_tabs_come_with_the_preview_and_the_selected_one_stands_out_in_every_theme`` ב‑``tests/test_edit_page_frame_browser.py`` מודד את הקו ואת הניגודיות בכל ערכה.
- **הגובה של ה‑Split View כשהתצוגה דלוקה — גובה, לא תקרה.** ``.split-view.is-active .split-panels`` ב‑``split-view.css`` מקבל ``height`` (מ‑768px ומעלה), וזה הכלל היחיד שקובע את גובה הפאנלים. עד אוקטובר 2026 זו הייתה תקרה (``max-height``), ולכן הגובה נקבע לפי אורך התוכן: מסמך ריק כיווץ את העורך ואת התצוגה. ההערה הגדולה מעל הכללים ב‑``split-view.css`` מפרטת את כל שרשרת הגובה, ו‑``tests/split-view-editor-height.test.js`` אוכף אותה.
- **מתחת לתצוגה — רק הודעת שגיאה.** בכל עמודי העורך שורת המידע (``.split-preview-meta``: שפה, גודל, זמן) מוסתרת, והסטטוס (``.split-preview-status``) מוצג רק במצב ``error``. שאר הסטטוסים נראים ממילא במקום אחר: "טוען תצוגה חיה..." בשכבה מעל התצוגה (``.is-loading``), ו"אין תוכן להצגה." בתוך התצוגה. השגיאה כן מוצגת, כי כשהרינדור נכשל התצוגה ממשיכה להציג את הרינדור הקודם, ובלי ההודעה הוא היה נראה תקין. הכלל ב‑``split-view.css``; עד נובמבר 2026 הוא ישב רק בעורך הציבורי, ובעמודי העריכה וההעלאה הוצגו מתחת לתצוגה ``markdown • 8.6 KB • 207ms`` ו"התצוגה מעודכנת.". ``updateMeta`` ב‑``live-preview.js`` ממשיך לעדכן את שורת המידע, והטוקן ``--split-preview-meta`` נשאר, כך שאפשר להחזיר אותה בשינוי של הכלל לבדו. ``test_under_the_preview_only_an_error_is_shown`` ב‑``tests/test_edit_page_frame_browser.py`` בודק את שני המצבים, וטסט הנייר (``tests/test_live_preview_paper_browser.py``) מודד את הניגודיות של הודעת השגיאה בכל ערכה.
- **בלי קו גרירה בין הפאנלים.** העורך והתצוגה בחצי‑חצי (``flex: 1`` של ``.split-panel``). ``.split-resizer`` הוסר מכל עמודי העורך, יחד עם הטוקנים ``--split-resizer-*`` ו‑``--split-editor-ratio``: במגע הגרירה הסתיימה ב‑``pointercancel`` ולא ב‑``pointerup``, מאזין התזוזה נשאר רשום, וכל גלילה אחר כך שינתה את רוחב הפאנלים. ומצב "דלוק" של כפתור Live Preview נצבע לפי ``.split-view.is-active .split-toggle`` ולא לפי ``aria-pressed``, כי בעורך הציבורי לכפתור אין ``aria-pressed`` (:doc:`/webapp/markdown-editor`).
- **גלילה מסונכרנת בין העורך לתצוגה — לפי שורות, לא לפי אחוזים.** בכל עמודי העורך, כשהתצוגה החיה דלוקה, גלילה בעורך מביאה את התצוגה לאותו מקום בטקסט, וגלילה בתצוגה מביאה את העורך. המנוע הוא ``webapp/static/js/live-preview-scroll-sync.js``, ו‑``setupScrollSync`` ב‑``live-preview.js`` מחבר אותו; ההערה בראש המנוע מפרטת את כל ההחלטות.

  - **למה לא אחוזים.** ב‑``/compare/paste`` ובהשוואת הקומיטים כל צד זז באותו אחוז מהגובה שלו, וזה עובד כי שני הצדדים בנויים מאותן שורות. ב‑Markdown לא: תמונה היא שורה אחת בעורך ושטח גדול בתצוגה, ולכן אחוז זהה מראה בכל צד מקום אחר. כאן כל בלוק בתצוגה מסומן בשורות המקור שלו (``data-source-line`` / ``data-source-line-end``) ב‑``md-source-lines-plugin.js``, אותו תוסף שתצוגת המסמך מתקינה (עד נובמבר 2026 הוא היה כתוב בתוך ``md_preview.html``, והתצוגה החיה סימנה רק פריטי משימה). מהסימונים נבנות נקודות התאמה (``buildPoints``), ובעורך CodeMirror יודע את הגובה של כל שורה גם כשהיא נשברת לכמה שורות מסך. תרשים Mermaid שומר את הסימון של בלוק הקוד שהוא מחליף (``replaceWithHolder``). בתצוגה החיה מסומנים גם הקונטיינרים (``::: note``, ``::: details``) והאלרטים (``!!! note``), כי הכותרת שלהם תופסת גובה (``extraBlockTypes``, וההסבר בראש התוסף); ``::: details`` סגור נמדד בגובה ה‑``summary`` שלו, והבלוקים שבתוכו לא נכנסים. בתצוגת המסמך הם לא מסומנים, כדי לא לשנות את מה ש"העתק כמארקדאון" והפתקים נצמדים אליו.
  - **נקודת הקריאה זזה לפי המיקום במסמך** (``readingY``): בראש החלון כשהגלילה בהתחלה, בתחתית בסוף, ובאמצע לפי היחס. כך ההתחלה והסוף של שני הצדדים מתיישרים תמיד. ובכל שורה יש נקודת התאמה אחת, ולכן גם בין שני בלוקים צמודים בלי שורה ריקה (כותרת ומיד אחריה כותרת) התצוגה לא קופצת.
  - **מי מוביל:** הצד שהמשתמש עשה בו משהו אחרון — גלגלת, מגע, לחיצה, מקלדת או פוקוס (``INTENT_EVENTS``). רק גלילה שלו מזיזה את הצד השני, והגלילה שהמנוע עושה לא חוזרת אליו כהד. אחרי כל רינדור של התצוגה הצדדים מתיישרים מחדש לפי הצד המוביל, ולכן כשכותבים, התצוגה מראה את מה שכותבים. ובזמן הרינדור עצמו — מהרגע שהתוכן מוחלף ועד שהתרשימים שליד החלון במקומם — אין סנכרון: הצד השני מחכה, ואז זז פעם אחת (``contentCleared`` לפני ההחלפה ב‑``renderClientMarkdown``). תרשים רחוק מצויר רק כשמתקרבים אליו, ואז הגובה משתנה והצדדים מתיישרים שוב (``contentResized``; :ref:`webapp-markdown-editor-loading`). וכשמקלידים בזמן שתרשים מצויר, רינדור חדש מתחיל לפני שהקודם נגמר; רק האחרון שומר את התוצאות שלו — הסנכרון ומיפוי הצ'קבוקסים — כי כל מסלול שמחליף את התוכן בתצוגה מקדם את מספר הרינדור (``invalidateRenderedContent`` ב‑``live-preview.js``).
  - **מתי אין סנכרון:** בעורך הפשוט (textarea), בטלפון במעבר בין הלשוניות (שם מוצג פאנל אחד בכל פעם) — שתיהן החלטות של המשתמש, נובמבר 2026 — ובתצוגה בלי סימוני שורות: HTML, ורינדור מהשרת כשהרינדור בדפדפן נכשל. שם אין סנכרון בכלל, ולא גלילה לפי אחוזים במקומו.
  - **הבדיקות.** ``tests/live-preview-scroll-sync.test.js`` בודק את החשבון, ו‑``tests/md-source-lines-plugin.test.js`` את הסימון. בדפדפן: ``tests/test_markdown_editor_browser.py`` (כותרת שמוצבת בנקודת הקריאה של צד אחד נמצאת בנקודת הקריאה של השני, בשני הכיוונים; הכותרת של כל קונטיינר; ההתחלה והסוף; כתיבה בסוף המסמך; שהצד שגוללים בו לא נמשך אחורה; שגלילה בזמן רינדור מחכה לסופו; ושרינדור שרינדור חדש הקדים אותו לא שומר את התוצאות שלו) ו‑``tests/test_edit_page_frame_browser.py`` (עורך עם מספרי שורות, ושבעורך הפשוט אין סנכרון). המדידה המשותפת להם ב‑``tests/_scroll_sync_harness.py``, וכל בדיקת יישור מוודאת גם שגלילה לפי אחוזים הייתה נכשלת על המסמך שלה.
- **צבעי הקוד בערכה מותאמת או משותפת — גם בייצוא ל‑HTML מעוצב.** בבלוק של ערכה מותאמת או משותפת ב‑``md-content-colors.css``, ``--hljs-*`` נגזרים ממשתני הערכה (מילת מפתח ב‑``--primary``, מחרוזת ב‑``--success``, הערה ב‑``--text-muted`` וכו'), וכללי ``#md-content .hljs-*`` מחברים אליהם את מחלקות highlight.js. הייצוא ל‑HTML מעוצב קורא את שני החלקים האלה מהקובץ, בין הסימונים ``export-hljs-palette`` ו‑``export-hljs-rules``, לכל ערכה שאין לה צבעי highlight.js משלה (``export_hljs_fallback_css`` ב‑``webapp/markdown_editor.py``), כך שהקובץ נצבע כמו התצוגה בלי עותק שני של הפלטה. מי שמזיז את השורות או את הסימונים שובר את הייצוא, ו‑``tests/test_styled_export_skeleton.py`` נכשל.
- ``theme_preview.html`` ו‑Reader modes ב‑``md_preview.html`` נשארים Hardcoded לצורכי תצוגת פלטות – אין להמיר אותם ל‑`var()` כדי לשמור על נאמנות ל‑brand colors.

הנחיות למפתחים (Best Practices)
--------------------------------

- ❌ אין לציין HEX בקבצי רכיבים (למעט חריגים מתועדים).  
  ✅ תמיד להשתמש ב‑``var(--token-name)`` ולוודא שהטוקן עלה לטבלת הרפרנס.
- **פס גלילה ברכיב — בדרך כלל בלי כלל משלו.** הכלל הגלובלי ``::-webkit-scrollbar`` בבלוק ה‑``<style>`` של ``base.html`` קובע את העובי בשני הצירים (``width`` לפס האנכי, ``height`` לאופקי) מ‑``var(--scrollbar-width)``, והצבעים מגיעים מהכללים הגלובליים שם ומהדריסות לפי ערכה ב‑``dark-mode.css`` וב‑``high-contrast.css``. רכיב שצריך עובי או צבע אחרים כותב כלל עם הבורר שלו, כמו ``.result-card-snippet ::-webkit-scrollbar`` ב‑``global_search.css``.
- **אין** ``::-webkit-scrollbar`` **בלי בורר בקובץ של עמוד או רכיב.** כלל כזה חל על כל רכיב נגלל בעמוד — הסייר, הקוד, פתקים ומודאלים מהנבבר — ודורס את הכללים הגלובליים. כך היה ב‑``repo-browser.css`` עד נובמבר 2026: בדפדפן הריפו הפסים היו בצבע כהה קבוע בכל ערכה שאין לה דריסה משלה, ובעובי שלא תאם לשאר האתר. ``tests/test_page_wide_scrollbar_owners.py`` נכשל על כלל כזה מחוץ ל‑``base.html`` ולשני קובצי הערכות.
- **ערך שאינו** ``auto`` **ב‑**\ ``scrollbar-width`` **או ב‑**\ ``scrollbar-color`` **מכבה את** ``::-webkit-scrollbar`` **באותו אלמנט, גם בכרום.** האלמנט עובר לפס הגלילה הסטנדרטי של הדפדפן, בלי העובי ובלי הצבעים של הערכה (MDN, העמוד של ``::-webkit-scrollbar``). נמדד בכרומיום 153, נובמבר 2026: אלמנט עם ``scrollbar-width: thin`` לבדו, ואלמנט עם ``scrollbar-color`` לבדו, קיבלו שניהם פס עבה יותר בצבעי הדפדפן במקום הפס של הערכה. לכן ``scrollbar-width: thin`` אינו תוספת שקופה "בשביל Firefox": מוסיפים אותו רק לרכיב שמוותר בכוונה על פס הגלילה של הערכה.
- **במסמך Markdown, הפס של בלוק קוד ושל טבלה רחבה נראה רק בזמן גלילה** — בתצוגת המסמך ובתצוגה החיה (בקשת המשתמש, דצמבר 2026). ``webapp/static/js/md-scrollbars.js`` רושם מאזין אחד על המכל (``#md-content``, ובתצוגה החיה ה-canvas) ומסמן ב-``data-md-scrolling`` את האלמנט שגולל, מתחילת הגלילה עד ``scrollend``; בדפדפן בלי ``scrollend`` — עד ``FALLBACK_QUIET_MS`` בלי אירוע גלילה. הכלל ב-``md-content-layout.css`` צובע בשקוף את הידית, המסילה והפינה של מי שאינו מסומן, ורק תחת מכל שנושא ``data-md-scrollbars``, שהמודול כותב אחרי שהמאזינים נרשמו: בלי המודול, וב-HTML של הייצוא, הפס גלוי כמו בכל מקום אחר. ארבעה דברים שהכלל נשען עליהם: (1) **הצבע ולא הגודל** — פס ברוחב 0 היה מזיז את מה שמתחת בכל תחילה וסוף של גלילה; (2) **לא** ``scrollbar-color``, מהסיבה שבבולט הקודם; (3) **בבלוק קוד גולל ה-**\ ``code`` **ולא ה-**\ ``pre`` (``#md-content .hljs``), ובבלוק עברי גם קטע הקוד הפנימי (``.rtl-code-ltr``), ולכן הבורר הוא ``pre *`` ולא ``pre``; (4) **בערכת ניגודיות גבוהה הפס נשאר גלוי**, כי ``high-contrast.css`` צובע אותו עם ``!important``. ההחלטות שבמודול מפורטות בהערה שבראשו, והבדיקות — באצבע אמיתית ולפי הפיקסלים של שורת הפס — ב-``tests/test_md_scrollbar_while_scrolling_browser.py``.
- כלל אצבע:  
  - צריך צבע שחוזר בכמה קומפוננטות → טוקן סמנטי (Level 2).  
  - צריך גוון שמזוהה עם רכיב מסוים (צלחמת חיפוש, טאב מסוים) → טוקן רכיב (Level 3) + Overrides.  
- Inline styles ב‑HTML/JS: צרו מחלקה ב‑CSS שמפנה ל‑``var()``. אם חייבים Inject דינמי (למשל Sticky Notes) – חשבו צבעים דרך טוקנים קיימים (`--text-on-primary`, `--danger-bg`).
- `color-mix()` (אופציונלי): עדיף על שקיפות ידנית כאשר צריך לשלב צבעים קיימים.
- ``[data-theme="..."]`` הוא הסלקטור היחיד לשינוי Theme. אין להשתמש שוב ב‑``prefers-color-scheme`` מלבד בקוד Legacy שכבר קיים ב‑``markdown-enhanced.css`` (TODO לעדכן).

.. important::

   **Whitelist חיוני לכל ערכה — אישית וציבורית כאחת**

   ``ALLOWED_VARIABLES_WHITELIST`` (ב-``services/theme_parser_service.py``) מסנן את הטוקנים בכל המסלולים: ייבוא ערכה אישית, יצירה ועדכון של ערכה קיימת, ופרסום ערכה ציבורית. טוקן שאינו ברשימה נזרק. אזהרה בלוג נרשמת רק כשהסינון עובר דרך ``validate_and_sanitize_theme_variables``: ייבוא קובץ (``import_theme`` ב-``webapp/themes_api.py``, בשני הפורמטים) והוספת ערכה מוכנה (``apply_preset_to_user``). בלולאות שבודקות מול הרשימה ישירות הטוקן נזרק בלי לוג: ``create_theme``, ``update_theme`` ו-``save_custom_theme`` ב-``webapp/themes_api.py``, ופרסום ועדכון של ערכה ציבורית (``SharedThemeService._filter_and_validate_colors``).

   אם מוסיפים טוקן חדש שערכה אמורה להיות מסוגלת לקבוע — מספיק לעדכן את ה-whitelist: הרשימה ב-:doc:`/webapp/custom_themes_guide` נמשכת ממנו בכל בנייה.

דוגמת קוד – לא תקין לעומת תקין
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: css

   /* ❌ לא תקין – צבעים קשיחים */
   .global-search-card {
       background: #ffffff;
       color: #1c1c1c;
       box-shadow: 0 30px 60px rgba(7, 7, 31, 0.35);
   }

   /* ✅ תקין – מסתמך על טוקנים */
   .global-search-card {
       background: var(--card-bg);
       color: var(--text-primary);
       box-shadow: var(--search-card-shadow, 0 20px 40px rgba(0,0,0,0.25));
   }

Component Tokens ו‑Theme Builder
--------------------------------

.. note::

   המפרט הרשמי של Theme Builder מתועד ב‑Issue #2097 ובמדריכים שבתיקיית ``GUIDES/``.
   חלק ב' מוסיף **תמיכה בריבוי ערכות** (Multi-Theme) למשתמש מחובר.

- מטרות ה‑Builder:
  - בונה ערכה ב‑``/settings/theme-builder`` עם Live Preview מבודד שמצרוך ``var(--token)`` בלבד ולא משפיע על שאר ה‑UI עד לשמירה.
  - מעבר ממבנה ערכה אחת ל‑**מערך ערכות**: ``users.custom_themes`` (עד 10 ערכות למשתמש).
  - רק ערכה אחת יכולה להיות פעילה בכל רגע (``is_active=True``).
  - הזרקה אוטומטית של הערכה הפעילה דרך ``<style id="user-custom-theme">`` ב‑``base.html`` כאשר ``data-theme="custom"``.
  - תאימות לאחור: פונקציית ``get_custom_theme`` בודקת קודם ``custom_themes`` (מבנה חדש), ואז fallback ל‑``custom_theme`` (מבנה ישן).

- API (Multi-Theme):
  - ``GET /api/themes`` – רשימת הערכות של המשתמש **ללא** ``variables`` כבדים
  - ``POST /api/themes`` – יצירת ערכה חדשה (כולל מגבלת 10)
  - ``GET /api/themes/<id>`` – פרטי ערכה כולל ``variables`` לעריכה
  - ``PUT /api/themes/<id>`` – עדכון ערכה
  - ``POST /api/themes/<id>/activate`` – הפעלת ערכה (מכבה את השאר + מעדכן ``ui_prefs.theme="custom"``)
  - ``POST /api/themes/deactivate`` – ביטול כל הערכות וחזרה ל‑Classic
  - ``DELETE /api/themes/<id>`` – מחיקת ערכה (אם הייתה פעילה: חוזרים ל‑Classic)

- UI:
  - Sidebar "הערכות שלי" עם רשימה, אינדיקציה לערכה פעילה/נבחרת, וכפתור "ערכה חדשה".

- כאשר מוסיפים טוקן חדש:
  1. הוסיפו ערך ברירת מחדל ל‑``:root`` בתוך בלוק ה‑``<style>`` שב‑``webapp/templates/base.html``.
  2. הוסיפו Overrides בבלוקים של כל Theme שדורש התאמה.
  3. אם הטוקן שייך לרכיב ספציפי, הגדירו אותו גם בקובץ הרכיב (למשל ``split-view.css``) כדי לא לאבד הקשר.
- Theme Builder (או Override ידני) נעשה באמצעות ``<style id="user-custom-theme">`` שמוזרק בסוף ה‑``<head>``. כך ניתן לאפשר Overrides בטוחים:

  .. code-block:: html

     <style id="user-custom-theme">
       :root[data-theme="custom"] {
         --primary: #ff6f61;
         --bg-primary: #0f1117;
         --text-primary: #f5f5f5;
         --btn-primary-bg: rgba(255,255,255,0.92);
       }
     </style>

- כאשר מבצעים Override לתמה קיימת (בידיים היום או דרך Theme Builder בעתיד), כתבו את הטוקנים בתוך ``:root[data-theme="ocean"]`` באותו `<style>` כך שהערכים הדינמיים יגברו על ברירת המחדל.
- טוקנים חובה ל‑Theme מותאם אישית (גם בעתיד כשה‑Builder יהיה פעיל): `--primary`, `--secondary`, `--bg-primary`, `--bg-secondary`, `--text-primary`, `--text-secondary`, `--btn-primary-bg`, `--btn-primary-color`, `--glass`, `--md-surface`, `--md-text`.

.. _anim-utils-state-motion:

אנימציות של מעבר מצב (``AnimUtils``)
--------------------------------------

המקומות האלה בממשק זזים כשמשנים בהם מצב: מיזעור פתק (``—``), תפריט ⋮ בעמוד הקובץ, חלונית קיצורי הדרך (🚀) וחלונית האפקטים (🪄) בסרגל העליון, רשימת "שפות" ושלוש הרשימות שלידה בחיפוש הגלובלי (סוג החיפוש, מספר התוצאות והמיון), קבוצה בכרטיס "פיד אחרון" בדשבורד, צעד בצ'קליסט "צעדים ראשונים" בדשבורד, החלונית "קבצים אחרונים" שנפתחת מחלונית 🚀, הכפתור "בקשו מהסוכן לחלץ" בחיפוש בתיעוד, השאלה "למחוק?" על תגובה בשרשור של פתק, הנקודה של "עצר ומחכה לך" על שרשור של פתק, החותמת "הוחלט בלעדיך" על פתק, חלון אישור המחיקה של פתק, פתק שנמחק ומתפורר, צבע שנבחר לפתק ב-🎨, פתק חדש שיוצא מ-➕ או מ"הוסיפו פתק ראשון", חלון התיאור בעמוד האוספים, "הועתק ללוח" בחלון השיתוף, ההודעה "הטקסט הקודם שמור כאן" והחלפת הערכה בעורך הציבורי, מגירת ההתראות בתפריט "MD" ופס מספרי השורות בעמודי העריכה וההעלאה, כרטיס שנבחר בבחירה מרובה בעמוד הקבצים, ובעמוד ההגדרות — רשימת ההודעות בסיכום השחזור, תדירות הגיבוי ל-Drive ולדיסק, ובכרטיס של הגיבוי ל-Drive גם המספר ב"לשמור לפחות" וגיבוי שעבר לפח של Drive, ובעמוד הבית — פתק שהחוט הגיע אליו ופתק שהוחזר. כולם עוברים דרך ``window.AnimUtils`` ב-``webapp/static/js/utils/animations.js``, ש-``base.html`` טוען בכל עמוד — חוץ מרשימות ה-``<select>`` (``spring-select``), שמונפשות ב-CSS. התנועה נלקחה מהפתק "אנימציות לCk" ב-Ck (רכיבי React שמהם נלקחה התנועה בלבד, בלי הצבעים). התזמונים של האנימציות שרק ה-JS מריץ כתובים פעם אחת, ב-``AnimUtils.MOTION``; התזמון של כניסת פריטי תפריט — בטוקנים, כי הוא משותף ל-CSS ול-JS (בהמשך).

**מה כל אחד עושה, ואיפה הוא מחווט:**

- **מיזעור פתק** — הפתק מתקפל לשורת הכותרת ונפתח בחזרה, והתוכן מופיע בהדרגה. ``_toggleMinimizedAnimated`` ב-``sticky-notes.js``; מה שייחודי לפתק — :ref:`sticky-notes-minimize-motion`.
- **תפריט ⋮ בעמוד הקובץ** — הפריטים נכנסים אחד אחרי השני ונוחתים בקפיץ. ``animateMenuItems`` ב-``view_file.html``, דרך ``AnimUtils.cascadeMenu``. רק הפריטים זזים: ``clampDropdownToViewport`` כותב ``transform`` על המסגרת כדי להחזיק אותה בתוך המסך. הסגירה מיידית, כי ``_escapeIsTakenByOpenLayer`` בודק אם התפריט מצויר, ואנימציית סגירה הייתה בולעת את Escape בזמנה.
- **חלוניות הסרגל (🚀, 🪄) ורשימת "שפות"** — אותה כניסה, **מהפריט הקרוב לכפתור והחוצה**, כאילו הפריטים יוצאים מהכפתור שפתח אותם. ``cascadeMenuFrom`` ב-``base.html`` ו-``cascadeLanguages`` ב-``files.html``, דרך ``AnimUtils.cascadeFrom``. הסדר נגזר מהמרחק בין מלבנים שנמדדו (``byDistanceFrom``), ולא מכיוון העמוד: הוא נכון בשורה של המחשב, ברשת של ארבע עמודות בנייד, ברשימה שנפתחת כלפי מעלה, ובשני כיווני העמוד (H7). ברשימת "שפות" מונפשות רק השורות שגלויות ברשימה הנגללת: שורה מתחת לקצה הייתה נשארת שקופה עד תורה (``fill: 'backwards'``) גם אחרי שגוללים אליה. **ושתי החלוניות של הסרגל כתובות** ``overflow-x: clip`` **ולא** ``hidden``: ``hidden`` הפך אותן לקופסת גלילה שחותכת גם למעלה, והפריטים, שנכנסים מעט מעל מקומם, נחתכו בקצה העליון (נמדד, ``test_the_navbar_menus_do_not_clip_items_entering_from_above``). זו המלכודת שבסעיף "שימושים נוספים וחריגים", "מלכודת קופסת גלילה".
- **סוג החיפוש, מספר התוצאות והמיון, ותדירות הגיבוי בהגדרות (Drive ודיסק)** — ``<select>`` רגילים עם המחלקה ``spring-select``. בלעדיה את הרשימה שלהם מצייר הדפדפן (ובאנדרואיד — חלון של המערכת), ואותה אי אפשר להנפיש. ``appearance: base-select`` (כרום 135, גם באנדרואיד) מצייר את הרשימה כחלק מהעמוד, מעוגנת לתיבה, וה-``<select>``, הערכים ואירועי ה-``change`` לא משתנים. הכללים המשותפים ב-``webapp/static/css/spring-select.css``, בתוך ``@supports (appearance: base-select)``: דפדפן שאינו מכיר את התכונה מציג את ה-select הרגיל. **בורר חדש מקבל את המחלקה, ולא עותק של הכללים.** מה שמיוחד לשורה של החיפוש — רוחב התיבות והשורה שנשברת — נשאר ב-``global_search.css``. הרשימה היא המשטח הקשיח (``--solid-surface-*``), כמו "שפות" שלידה. לאפשרויות צבע מפורש, כי הן יורשות את צבע התיבה, ועל הרשימה הלבנה זה יצא לבן על לבן בערכת ברירת המחדל ובכהות. כלל שצובע ``option`` לרשימה של המערכת נכתב בתוך ``@supports not (appearance: base-select)``, אחרת הוא גובר על הצבע הזה. ``base-select`` גם אינו מתכווץ ואינו חותך את הטקסט כמו ה-select הרגיל, ומכאן שלושה כללים נוספים: התיבה ברוחב התוכן והטקסט בה אינו נשבר (בתיבה צרה החץ צויר מחוץ למסגרת, ו"חיפוש חכם" נשבר לשתי שורות ומתח איתו את שאר התיבות); השורה נשברת לשורה נוספת (``flex-wrap`` שבתבנית הוא מחלקה של Bootstrap, שאינו נטען, ולכן השורה מעולם לא נשברה, והתיבות גלשו מהשורה בטלפון); ותיבה חסומה — מספר התוצאות והמיון כשנבחר "תיעוד" — מקבלת את אותה שקיפות שה-select הרגיל החסום קיבל מכרום, כי ``base-select`` אינו מקבל אותה. האפשרויות נכנסות ב-``animation`` של CSS ולא ב-``transition`` (הכלל 3), בהשהיה ``sibling-index()``, והאנימציה מתחילה מחדש בכל פתיחה, כי הרשימה עוברת מ-``display: none`` לתצוגה.
- **קבוצה בפיד האחרון** — הקבוצה נפתחת ונסגרת במקום, השורות עולות פנימה בהשהיה מדורגת, והחץ מסתובב. ``animateGroupToggle`` ב-``dashboard.html``. הזווית שהחץ מתחיל ממנה נמדדת **לפני** ההחלפה (``rotationOf``), כי אחריה הסגנון כבר שווה ליעד, והחץ היה קופץ בלי להסתובב. כך גם הקשה חוזרת באמצע הסיבוב ממשיכה מהזווית שרואים (``rotateFrom``). את זווית היעד קובע כלל ה-CSS. הגובה נמדד ולא נקבע: בקבוצת הקבצים יש "טען עוד", וגובה קבוע היה חותך אותה בשקט (H7). הפתיחה בטעינה במסך רחב ו"הצג הכול" אינן מונפשות.
- **צעד בצ'קליסט "צעדים ראשונים"** — הצעד נפתח ונסגר במקום בקפיץ, הגוף מופיע בהדרגה כבלוק אחד — בלי השהיה מדורגת, כי הוא פסקה, כפתור וטיפ ולא רשימה — והחץ מסתובב כמו בקבוצה בפיד. ``toggleStep`` ב-``dashboard.html``. הצעד הוא ``<details>``, שנפתח ונסגר בעצמו, ולכן ברירת המחדל של הלחיצה על ה-``summary`` נעצרת, ו-``open`` מתחלף בתוך ה-``mutate`` של ``animateHeight``. Enter ורווח על ה-``summary`` מפעילים את אותה לחיצה, כך שגם המקלדת עוברת באנימציה. מונפשת הקופסה שמציירת את הצעד, ``.first-steps-item``, עם ``clip``, כמו הקבוצה בפיד. מה שהמשתמש רואה — :ref:`webapp-first-steps`.
- **"בקשו מהסוכן לחלץ"** — בלחיצה הכפתור מתכווץ לרוחב של "מחלץ" והתוכן מופיע בהדרגה (``morph-popover``), ובאותו זמן הוא קופץ קלות (``command-button``). "מחלץ" מתחיל לזוז רק כשהכיווץ נגמר. אחרי כשל שכדאי לנסות שוב הכפתור מתרחב בחזרה; אחרי תשובה הוא יורד מהמסך, והשורה שלו מתקפלת בקפיץ (``sidebar-collapse``) כך שהתשובה עולה למקומו. ``setDocsExtractRunning`` ו-``retireDocsExtract`` ב-``global_search.js``, דרך ``AnimUtils.animateWidth``, ``AnimUtils.animateHeight`` ו-``AnimUtils.play``, בתזמונים ``MOTION.extractMorph``, ``MOTION.extractMorphContent``, ``MOTION.extractPress`` ו-``MOTION.extractCollapse``. ``animateWidth`` ו-``animateHeight`` הן אותה פונקציה בשני צירים (``animateSize``): גדילה מונפשת בגודל עצמו, וכיווץ בערך המינימלי. כיווץ עד 0 — שורה שהתוכן היחיד שלה יצא — מונפש, ואלמנט שאחרי השינוי לא מצויר בכלל (``display: none``) לא; עד 29.11.2026 גם קיפול עד 0 לא הונפש. המדידה שלה היא ``getBoundingClientRect``, שכולל ``transform``, ולכן הקפיצה מתחילה אחרי המדידה ומבוטלת לפני ההרחבה בחזרה; אחרת ההרחבה הייתה מכוונת לרוחב מוגדל, וקופצת בסוף (נמדד בכרומיום 158 ב-29.11.2026, בהרצה בלי הביטול: 224px במקום 211; ``test_an_extract_that_ends_during_the_press_grows_back_to_the_real_width`` נכשל עליה). הנצנוץ של הכפתור במצב רגיל הוא ``animation`` של CSS ב-``global_search.css``, ומה שהמשתמש רואה — :ref:`global-search-docs`.
- **"הצג עוד" בתיאור של קובץ** — בטלפון התיאור נפתח ונסגר במקום, בגובה חלק ובלי קפיץ: "אקורדיון נושם" מ-``motion-gallery.html`` ב-Ck. ``file-description.js``, דרך ``AnimUtils.animateHeight``, בתזמון ``MOTION.fileDescFold``. מה שהמשתמש רואה — :ref:`webapp-file-description`.
- **"קבצים אחרונים"** — החלונית צומחת מתוך הכפתור 🕓 אל מקומה במרכז, והרשימה נכנסת רק אחרי שהצמיחה נגמרה: רשימה שהייתה מגיעה באמצע הייתה משנה את הקופסה, והחלונית הייתה קופצת. ``showRecentFiles`` ב-``base.html``. בלי כפתור (קריאה מתוך קוד) נשארת הכניסה של CSS, ``modalSlideUp``.
- **ההודעות בסיכום השחזור** — "N הודעות על השחזור" נפתח ונסגר במקום בקפיץ, השורות עולות פנימה בהשהיה מדורגת, והחץ מסתובב: ``expand-card`` של finesse. ``toggleRestoreMessages`` ב-``settings.html``, דרך ``AnimUtils.animateHeight``, ``AnimUtils.rotateFrom`` ו-``AnimUtils.play``, בתזמונים ``MOTION.restoreFold``, ``restoreChevron``, ``restoreRow`` ו-``restoreRowFade`` — אותם ערכים של הקבוצה בפיד האחרון, אבל ברשומות משלהם, כדי שאפשר יהיה לכוונן אחד בלי השני. הטקסט ב-``--text-primary`` ו-``--warning`` צובע רק את האייקון: ``--warning`` על הרקע הבהיר של rose-pine-dawn נמוך מ-4.5:1. מה שהמשתמש רואה — :ref:`sticky-note-backup`.
- **החותמת "הוחלט בלעדיך" על פתק** — בנגיעה הראשונה בפתק היא עפה בקשת קצרה מעל הטקסט לשורת השם, ושם ניצוצות קצרים חגים סביבה (``spark-badge`` של finesse); בכיבוי היא ננעצת ונעלמת בהדרגה. ``_stampLand``, ``_stampSparks`` ו-``_stampPress`` ב-``sticky-notes.js``, דרך ``AnimUtils.rectDelta`` ו-``Element.animate`` על רוח שיורדת כשהתנועה נגמרת, בתזמונים ``MOTION.stampFlight``, ``stampSpark``, ``stampPress`` ו-``stampFade``. הריחוף שלה הוא ``animation`` אינסופית של CSS, ולכן יש לו ``animation: none`` מפורש בהפחתת תנועה. מה שייחודי לפתק — :ref:`sticky-notes-decision-stamp-ui`.
- **"עצר ומחכה לך" על שרשור של פתק** — נקודה אדומה שמופיעה בקפיצה קטנה, פעם אחת, כשתגובה מסומנת מגיעה בעמוד פתוח (``bellPop`` של ``bell-button`` ב-finesse). **כשהחלונית של השרשור פתוחה** הבועה שלו פעילה ושותקת, והקפיצה עוברת לתווית "עצר ומחכה לך" ליד שם הכותב (``open.popLabel``). ``_knockPop`` ב-``sticky-notes.js``, דרך ``AnimUtils.play``, בתזמון ``MOTION.knockPop``. הדפיקה עצמה — שתי נקישות בכל מחזור — היא ``animation`` אינסופית של CSS, ולכן יש לה ``animation: none`` מפורש בהפחתת תנועה, וכל הדפיקות במסך באותו שלב (``alignKnocks``). מה שייחודי לשרשור — :ref:`sticky-notes-threads-blocked-ui`.
- **"למחוק?" על תגובה בשרשור** — השאלה צומחת מתוך הפח אל מקומה בתחתית התגובה, עם הפינות (``morph-tooltip``). ``_morphDeleteConfirm`` ב-``sticky-notes.js``, דרך ``AnimUtils.morphFromRect``, בתזמון ``MOTION.commentConfirm``. מה שנלקח מ-``morph-tooltip`` הוא המיקום, הגודל והפינות; השקיפות שהרכיב מוסיף לא נכנסה, כי ``morphFromRect`` אינו מנפיש שקיפות. מה שייחודי לשרשור — :ref:`sticky-notes-threads-comment-actions`.
- **חלון אישור המחיקה של פתק** — החלון "למחוק את הפתק?" צומח מה-``×`` אל מרכז המסך (``flip-dialog`` של finesse), כמו "קבצים אחרונים". ``_growDeleteConfirm`` ב-``sticky-notes.js``, דרך ``AnimUtils.morphFromRect`` ו-``AnimUtils.play``, בתזמונים ``MOTION.morph``, ``morphContent`` ו-``morphBackdrop``. הסגירה מיידית.
- **חלון התיאור בעמוד האוספים** — ℹ️ בכרטיס צומח לחלון במרכז המסך, ובסגירה החלון מתכווץ בחזרה לתוכו, ושתי הפינות התחתונות נגררות אחריו כטיפות ונמסות לתוכו: ``MorphTooltip`` בגרסה המשופרת שהמשתמש מסר, עם פילטר "goo". ``openDescriptionModal`` ב-``collections.js``, בתזמונים ``MOTION.descOpen``, ``descClose``, ``descDropClose``, ``descWordsIn``, ``descWordsOut``, ``descGlyphHide`` ו-``descGlyphShow``. **זה המקום שרץ ב-transition של CSS ולא ב-Web Animations** (``transition`` ולא ``Element.animate``) — החריג של הכלל השלישי למטה: לחיצה באמצע התנועה ("סגור" באמצע הצמיחה, ℹ️ באמצע הסגירה) הופכת את הכיוון מהמקום שבו הצורה נמצאת, ו-``transition`` עושה את זה בעצמו. **הכלל הראשון נשמר בשתי שכבות:** ה-``<dialog>`` נסגר מיד והמיקוד חוזר ל-ℹ️, והצורה ממשיכה בשכבה ``.desc-morph`` של העמוד, שקופה ללחיצות — ולכן ℹ️ לחיץ באמצע הסגירה. הטיפות נסגרות בעקומה של הגוף ולא בזו של הרכיב — ההסבר והמדידה ליד ``MOTION.descDropClose``. **שכבת הצורה היא נקודה בפינת המסך, ולא שכבה על כל המסך, ולרקע אין טשטוש** (``backdrop-filter``): פילטר מחושב על כל השטח של השכבה שהוא עליה, ועל שכבה בגודל המסך הצל של הצורה חושב על כל המסך בכל פריים (``collections.css``). **שלושה מקרים שבהם הצורה יורדת מיד, בלי לנחות:** ℹ️ זז באמצע הסגירה (העמוד נגלל או שגודל המסך השתנה — הגלילה נשארת חופשית), ביקשו פחות תנועה בזמן שהחלון פתוח (הבדיקה של ``descMotion`` חוזרת בסגירה ובפתיחה מחדש), ו-ℹ️ כבר אינו בעמוד. ההעתק ממשיך גם מהגלילה של התיאור, ולכן תיאור ארוך שגללו בו אינו קופץ לראשו בסגירה ובפתיחה מחדש. ``tests/test_collection_description_dialog_browser.py`` בודק את הצמיחה, את החזרה, את ההיפוך בשני הכיוונים, את הטיפות את הפחתת התנועה, את הגלילה ואת המסך הנמוך, עם ריצות בקרה.
- **פתק שנמחק מתפורר** — אחרי שהשרת אישר את המחיקה, הפתק מתפורר לחתיכות שנסחפות שמאלה: "נמחק לתמיד" (``.fx-dust``) ממילון התנועה של המשתמש. ``crumbleNote`` ב-``utils/note-paper.js``, המשותף עם עמוד הבית (:ref:`webapp-home`), דרך ``AnimUtils.canAnimate`` ו-``Element.animate``, בתזמון ``MOTION.noteCrumble``. **הכלל הראשון נשמר בצורה של החותמת:** הפתק עצמו יורד מיד, ומה שמתפורר הוא העתק שלו בשכבה משלו. ``fill`` נמצא רק על ההעתק ועל החתיכות, והשכבה כולה יוצאת כשהתנועה נגמרת (``removeWhenDone``), ולכן גם הכלל השני נשמר. מה שייחודי לפתק — :ref:`sticky-notes-delete-ui`.
- **צבע שנבחר לפתק ב-🎨** — הצבע יוצא מהמשבצת שנלחצה, עף בקשת קצרה אל הפתק, ומשם נמשך עליו במכחול עד הקצוות: "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש, וזריקה לפניו. ``preparePaintThrow``, ``throwPaint`` ו-``coverForPaint`` ב-``utils/note-paper.js``, המשותף עם עמוד הבית (:ref:`webapp-home`), דרך ``AnimUtils.canAnimate``, ``Element.animate`` וקנבס שמצויר ב-``requestAnimationFrame``, בתזמונים ``MOTION.notePaint``. **הכלל הראשון נשמר בשתי שכבות:** הפתק בצבע החדש, השמירה יוצאת והחלון יורד — מיד, כמו בלי התנועה; ומעל הנייר, מתחת לתוכן, מונח קנבס בצבע **הישן**, שהמכחול צובע בחדש, ובסוף הוא יורד ומתחתיו הצבע האמיתי. מה שמתעמעם הוא העתק של החלון, בשכבה ``.sticky-note-throw`` ב-``_dialogHost``, יחד עם הטיפה שעפה. ``fill`` נמצא רק על מה שבשכבה, והשכבה והקנבס יוצאים בסוף בכל מסלול, ולכן גם הכלל השני נשמר. **מלכודות של הערכות הכהות, שקטות לגמרי בבהירה** — ה-``transition`` של ``dark-mode.css`` ("מלכודת ספציפיות ב-transition" בסעיף "שימושים נוספים וחריגים"): שני הצבעים נלקחים מהפלטה ולא מ-``getComputedStyle``, שבזמן ה-``transition`` מחזיר צבע ביניים; והצבע של הטיפה מונפש ב-``fill`` של ה-``path`` עצמו. רק הבורר מפעיל את התנועה: צבע שהגיע ממכשיר אחר או מ-MCP מתחלף בשקט, כמו שהמילון אומר. מה שייחודי לפתק — :ref:`sticky-notes-paint-ui`.

- **"הועתק ללוח" בחלון השיתוף** — אחרי שהקישור הועתק, הכפתור שנלחץ מקבל ✓ ומסגרת בצבע ההצלחה של הערכה (``is-copied`` — המצב, מיד), ושכבה בצורת הכפתור קופצת ממנו למעלה ושמאלה ונעלמת: ``.fx-copied`` ממילון התנועה של המשתמש (הכרעת המשתמש, דצמבר 2026). ``markCopied`` ב-``share-link.js``, דרך ``AnimUtils.play``, בתזמון ``MOTION.shareCopied``. השכבה (``.share-link-ghost``) שקופה ב-CSS, ולכן כשהתנועה נגמרת לא נשאר כלום, בלי ``fill: 'forwards'``. אחרי ``COPIED_HOLD_MS`` החלון נסגר.

- **"הטקסט הקודם שמור כאן" בעורך הציבורי** — ההודעה עם "שחזר" עולה מתחת לקצה המסך ונוחתת בקפיץ: "הודעה קופצת עם ביטול" מ-``motion-gallery.html`` ב-Ck, בלי פס הזמן שמתרוקן, כי היא לא נעלמת לפי זמן. ``show`` ב-``createRestore`` (``editor-tidy.js``), דרך ``AnimUtils.play``, בתזמונים ``MOTION.restoreRise`` ו-``restoreFade``. הסגירה מיידית. ראו :ref:`webapp-markdown-editor-tidy`.

- **הערכה של העורך הציבורי** — לחיצה על הכפתור העגול מחליפה בין הכהה לבהירה, והצבע החדש יוצא מהכפתור ומכסה את כל העמוד בכתם עם שוליים גליים: "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש, כמו בצבע של פתק, אבל על העמוד כולו. ``paint`` ב-``editor-theme.js``, דרך ``AnimUtils.canAnimate`` ו-``Element.animate``, בתזמון ``MOTION.themePaint``. **המקום היחיד שרץ על View Transition:** הדפדפן מצלם את העמוד לפני ההחלפה, והאנימציה היא ``clip-path`` על השכבה החדשה (``::view-transition-new(root)``). הכלל הראשון נשמר — הבחירה נשמרת לפני התנועה, והערכה מתחלפת גם כשהדפדפן מדלג עליה. בדפדפן בלי ``startViewTransition``, ולמי שביקש פחות תנועה, ההחלפה מיידית. ראו :ref:`webapp-markdown-editor-theme`.

- **מגירת ההתראות בתפריט "MD"** (עריכה והעלאה) — לחיצה על "התראות" מעלה מגירה מתחתית התפריט, שמכסה אותו בדיוק: "מגירה שעולה מלמטה" מ-``motion-gallery.html`` ב-Ck. גרירת הידית למטה מעבר ל-``SHEET_CLOSE_DRAG_PX`` סוגרת, וגרירה קצרה חוזרת למקום. ``setSheet`` ו-``bindSheetDrag`` ב-``markdown-toolbar.js``, דרך ``AnimUtils.play``, בתזמון ``MOTION.mdSheet``. התנועה מתחילה מהמקום שבו רואים את המגירה עכשיו (``_sheetOffset``), ולכן לחיצה באמצע ואצבע שעזבה ממשיכות משם. המצב, ה-``inert`` והפוקוס מתחלפים מיד. **השורות נכנסות בקצב הגלילה** — "שורות שנכנסות כשמגיע תורן" מאותה גלריה: ``animation-timeline: view()`` ב-``markdown-toolbar.css``, שכתוב אחרי הקיצור ``animation`` כי הקיצור מאפס אותו. אנימציה שקשורה לגלילה אינה מתקצרת בכלל הגלובלי של ``prefers-reduced-motion``, ולכן יש לה ``animation: none`` מפורש. דפדפן שלא תומך מציג את השורות בלי תנועה.

- **הכרטיס "גיבוי אוטומטי ל-Drive"** (הגדרות) — המספר ב"לשמור לפחות" מתגלגל בכיוון השינוי, וגיבוי שעבר לפח של Drive יוצא הצידה ונמוג: מה שאפשר לשחזר זז, ולא מתפורר כמו פתק שנמחק (``מילון_התנועה.html`` ב-Ck). ``renderKeep`` ו-``slideOut`` ב-``drive-backup-card.js``, בתזמונים ``MOTION.driveKeepRoll`` ו-``driveRowLeave``. הגלגול הוא ``transition`` שנכתב ב-``style`` של העמודה (החריג של הכלל השלישי), ולכן לחיצה באמצע ממשיכה מהמקום שרואים. ראו :ref:`backup-flow-drive-card`.

- **פס מספרי השורות** (עריכה והעלאה) — כשמציגים אותו שוב הוא נכנס מהצד שלו, ובהסתרה הוא נעלם מיד. ``toggleGutter`` ב-``editor-manager.js``, דרך ``AnimUtils.play``, בתזמון ``MOTION.gutterIn``. הצד נמדד ולא נגזר מהכיוון. ראו :doc:`/webapp/editor`.

- **כרטיס שנבחר בבחירה מרובה** (עמוד הקבצים) — הכרטיס שוקע כמה פיקסלים מכל צד, וחוזר כשהבחירה מתבטלת: "אלה אצלך ביד" (``.fx-picked``) מ-``מילון_התנועה.html`` ב-Ck. ``setCardSelected`` ב-``multi-select.js``, דרך ``AnimUtils.play``, בתזמון ``MOTION.filePick``. השקיעה כתובה כ-``scale`` על ``.file-card.selected``, ולא כ-``transform``: אנימציית הכניסה של ``.stagger-feed`` מחזיקה את ``transform`` גם אחרי שנגמרה. בחירה ששוחזרה בטעינת העמוד מופיעה שקועה, בלי תנועה. ראו :doc:`/webapp/bulk-actions`.

- **פתק חדש שיוצא מ-➕** — הכפתור מתכווץ ברגע הלחיצה, ואחרי שהשרת אישר שהפתק נוצר, הפתק הקטן שבאייקון גדל ונוסע אל המקום של הפתק: יוצא עגול, עובר מעט את הגודל שלו ומגיע עם פינות מרובעות, חוזר, והפינות מתעגלות; התוכן מופיע בהדרגה. "הוסיפו פתק ראשון" בלוח ריק — אותו דבר, מהכפתור עצמו. ההשראה היא ``morph-popover`` של finesse, אבל בעקומה שמתחילה לאט, שהמשתמש בחר בהדגמה מול זו של הרכיב. ``createNoteFromButton``, ``_pressButton`` ו-``_growNoteFrom`` ב-``sticky-notes.js``, דרך ``AnimUtils.springFromRect`` ו-``AnimUtils.play``, בתזמונים ``MOTION.noteBirth``, ``noteBirthContent`` ו-``noteBirthPress``. ``springFromRect`` בונה את התנועה מפריימים במרווח שווה, עם ``linear`` ביניהם, ולא מעקומה אחת כמו ``morphFromRect``: יש בה עלייה אל מעבר לגודל הסופי והירגעות בחזרה (``springProgress``, ועקומות הבזייה של ``cubicBezier``), והפינות יורדות עם ההתקדמות ונעצרות באפס כשהקפיץ עובר את הגודל הסופי. **הכלל הראשון נשמר בצורה של ההתפוררות:** הפתק עצמו במקומו מהרגע שהשרת ענה, שקוף עד שהעתק שלו נוחת בו, וההעתק בשכבה משלו. ``fill`` נמצא רק על ההעתק, והשכבה יוצאת כשהתנועה נגמרת, ולכן גם הכלל השני נשמר. מה שייחודי לפתק — :ref:`sticky-notes-new-note-motion`.

- **עמוד הבית** — פתק נמשך קלות כשהחוט נכנס אליו, המקום הריק של פתק שנמחק מופיע כשהאבק שוקע, ופתק שהוחזר חוזר למקומו. ``motion`` ב-``webapp/static_build/home-notes/page.mjs``, דרך ``AnimUtils.play``, בתזמונים ``MOTION.homeTug``, ``homeGone`` ו-``homeBack``. ראו :ref:`webapp-home`.

**שלושה כללים שכל הפונקציות שומרות:**

1. **המצב משתנה מיד, והאנימציה היא שכבה מעליו.** ``animateHeight`` ו-``animateWidth`` מקבלות את השינוי עצמו ומריצות אותו באותו רגע, ``play``, ``morphFromRect`` ו-``rotateFrom`` רצות אחריו, ו-``rotationOf`` רצה לפניו. מחלקה, ``hidden`` ושמירה לא מחכים לסוף, ולכן קוד שבודק את המצב — Escape, השבתת כפתורים, שמירה — לא רואה מצב ביניים.
2. **שום דבר לא נשאר אחרי הסוף.** אין ``fill: 'forwards'``, ולכן קוד שמודד גאומטריה (שמירת מיקום פתק, הצמדת תפריט למסך) קורא את הערכים האמיתיים. ``fill: 'backwards'`` בלבד, כדי שפריט שמחכה לתורו יחכה במצב ההתחלה.
3. **Web Animations או ``animation`` של CSS — לא ``transition``.** הסיבה היא מלכודת הספציפיות שבסעיף "שימושים נוספים וחריגים": ``transition`` שנכתב על מחלקה אחת נדרס בכל הערכות הכהות. אנימציה של ``Element.animate``, ו-``animation`` של CSS, אינן נוגעות בתכונה ``transition`` — ``tests/test_state_motion_browser.py`` בודק את תפריט ⋮ גם בערכה כהה, ומוודא שהכלל של ``dark-mode.css`` חל שם. **החריג: transition שכתוב ב-style של האלמנט.** הכלל של ``dark-mode.css`` אינו ``!important``, ולכן ``style`` גובר עליו בכל ערכה, ו-``transition`` כזה ממשיך מהערך שרואים כשהיעד מתחלף באמצע התנועה. חלון התיאור בעמוד האוספים, והמספר ב"לשמור לפחות" בהגדרות, בנויים עליו (למעלה).

**כניסת פריטי תפריט — מקור אחד ל-CSS ול-JS.** התנועה של ``spring-dropdown`` רצה גם מ-JS (⋮, 🚀, 🪄, "שפות") וגם מ-CSS (הרשימות של ``spring-select``), ולכן היא כתובה בטוקנים ``--motion-menu-*`` ב-``:root`` של ``animations.css``, יחד עם ה-keyframes ``menuItemSpringIn`` ו-``menuItemFadeIn`` שה-CSS משתמש בהם. ``AnimUtils.menuMotion`` קורא את הטוקנים בכל פתיחה — כמו שהפתקים קוראים את ``--thread-slot`` מה-CSS — ו-``cascadeMenu`` בונה מהם את אותן שתי אנימציות. טוקן שלא נמצא (עמוד שלא טען את ``animations.css``) פירושו בלי אנימציה, ולא אנימציה במשך אפס.

**פחות תנועה.** ``AnimUtils.canAnimate`` בודקת את ``prefers-reduced-motion`` בעצמה, ולאפשרויות של ה-select יש כלל ``animation: none`` משלהן. הכלל הגלובלי ב-``animations.css`` אינו מספיק: הוא מקצר משכים, אבל לא נוגע בהשהיות ולא באנימציות של ``Element.animate``. מי שביקש פחות תנועה מקבל את אותו שינוי מצב, בלי אף אנימציה.

**ומה שלא נכנס:** אנימציית ה-``roll-links`` מאותו פתק, לבורר הערכות. היא בנויה כולה על ריחוף עכבר (``group-hover``), ובטאבלט אין ריחוף.

בדיקות חובה לפני Merge
----------------------

- מעבר ידני על כל 8 הערכות דרך Theme Wizard + בדיקה מהירה של `localStorage`.
- בדיקת Split View + Markdown Preview (כולל לחצן "רקע לבן", מצבי Reader).
- בדיקת Live Preview / Sticky Notes / Login alert / RTL. הגלילה החלקה כבויה כברירת מחדל (ראו :doc:`smooth-scrolling`); לבדיקה נקודתית שלה מוסיפים ``?smooth_debug=1`` לכתובת.
- בדיקת Collections, Bookmarks, אוספים משותפים וה‑Glass badges.
- בדיקת נגישות ב‑High Contrast (יחס ניגודיות 4.5:1, focus outline, קישורים).
- עוגנים לטסטי דפדפן: אלמנט שטסט צריך לזהות מקבל ``data-testid`` שמתאר את **המצב שרונדר** (למשל ``agg-time-not-measured``), לא את הניסוח. הטסט נתלה בו ולא במחרוזת UI בעברית — שינוי ניסוח לא מפיל טסט, רינדור של הענף הלא נכון כן. ``data-testid`` אינו hook ל‑CSS ואין לעצב לפיו. כשלאלמנט כבר יש חוזה סמנטי יציב (``href``, ``id``, ``name``) — משתמשים בו ולא מוסיפים ``data-testid``. תקדים: ``webapp/templates/profiler_dashboard.html``.
- בדיקת שאין HEX קשיחים בקבצים שנגעתם בהם (`rg "#[0-9a-fA-F]{3,6}" webapp/static/css/<file>.css`).
- בדיקת WCAG ל‑Markdown Viewer (``bg-sepia`` ועוד) + ווידוא ש‑`--md-surface` לא הוחלף בטעות.
- מעבר בין Themes בזמן Live Preview כדי לוודא שאין FOUC (שימרו על setAttribute מוקדם).

.. _theming-site-fonts:

הגופן והאייקונים של האתר
------------------------

Heebo ו-Font Awesome מוגשים מהאתר עצמו, בשני גיליונות ש-``base.html`` טוען בראש כל עמוד: ``css/heebo.css`` ו-``css/font-awesome.min.css``. הדפדפן לא מציג את העמוד עד ששניהם מגיעים, ועד ינואר 2027 הם הגיעו מ-Google Fonts ומ-cdnjs, כלומר כל עמוד חיכה לשני אתרים זרים. גם עמוד האודות ו-``theme_preview.html``, שלא יורשים מ-``base.html``, טוענים אותם מכאן.

- **מי כותב אותם:** ``scripts/fetch_site_fonts.py``. לא עורכים אותם ביד. כדי לעדכן גרסה של Font Awesome משנים את ``FONT_AWESOME_VERSION`` ומריצים; Heebo ו-Gveret Levin מגיעים תמיד בגרסה האחרונה.
- **כתב היד של עמוד הבית** (Gveret Levin, :ref:`webapp-home`) מגיע באותה דרך, ב-``css/gveret-levin.css``, שנכנס לבאנדל של העמוד ואינו נטען בשום עמוד אחר. הסקריפט כותב גם את התבנית של הטעינה המוקדמת שלו, ``_gveret_levin_preload.html``, כי השמות שבה כוללים hash. אחרי עדכון שלו מריצים ``npm run build-home``.
- **hash בשם של כל קובץ גופן.** הכתובת שלו כתובה בתוך ה-CSS, בלי ``?v=``, והדפדפן שומר אותו לשנה. קובץ שהתוכן שלו השתנה מקבל שם חדש.
- **השם** ``font-awesome`` **חייב להישאר בכתובת של הגיליון:** ``base.html`` מחפש אותו, וכשהוא לא מוצא הוא מסתיר את האייקונים ומציג כיתוב במקומם (``no-fa-icons``).
- **גם הכפתורים ב-Heebo.** ``<button>`` לא יורש גופן, ועד ינואר 2027 כפתורים הוצגו ב-Arial וקישורים שנראים כמו כפתור ב-Heebo, בגובה אחר. הכלל של ``body`` ב-``base.html`` חל עכשיו גם על ``button``, עם שם הגופן ולא עם ``inherit``: כפתור ההעתקה יושב בתוך בלוק קוד, והיה מקבל את הגופן של הקוד. כפתור שצריך גופן אחר מקבל אותו מהמחלקה שלו. שדות ותפריטי בחירה (``input``, ``select``) עדיין לא יורשים, ומי שצריך כותב ``font-family: inherit``.
- **מה עדיין מגיע מבחוץ:** כתב היד של הפתקים (Gveret Levin), רק למי שהדליק אותו (``ensureHandwritingFont`` ב-``_note_fonts_head.html``); Bootstrap Icons בעמוד הקבצים ובדפדפן הריפו; והגופנים של עמוד הנחיתה ועמוד השיטה.

``tests/test_site_fonts.py`` בודק שכל קובץ שהגיליונות מבקשים קיים, ושהשם שלו תואם לתוכן.

שימושים נוספים וחריגים
----------------------

.. warning::

   ⚠️ **שים לב:** Sticky Notes, Reader Modes (`md_preview.html`) והקובץ ``theme_preview.html`` נשארים Hardcoded בכוונה לצורכי Preset/Brand. אין להמיר אותם ל‑``var()`` עד שתתועד חלופה רשמית, אחרת נשבור תצוגות קיימות.

- Collections (`webapp/static/css/collections.css`) עדיין מכיל צבעים קשיחים ישנים – כל שינוי חייב להמיר ל‑`var()` לפי טבלת הטוקנים.
- **וו דריסה לערכה בודדת (Collections).** שם הקובץ בכרטיס אוסף הוא ``<a>``, ולכן ``dark-mode.css`` צובע אותו ב-``var(--primary)`` דרך ``[data-theme="custom"] a`` — ספציפיות שגוברת על כלל המחלקה שב-``collections.css``. כרטיס האוסף נשאר לבן גם בערכה כהה, כך שערכה שה-``--primary`` שלה בהיר מקבלת שם קובץ בלתי קריא. הפתרון אינו דריסה גורפת אלא **וו בהצטרפות מרצון**: שני כללים על ``.collection-card__link`` ועל ``.workspace-card__link`` — שני המסכים שמציגים שמות קבצים — קוראים ``var(--collections-link-override, <הערך שנצבע היום>)`` — ``--primary`` במצב רגיל, ``--primary-dark`` ב-``:hover``. **הטוקן חייב להישאר ללא ערך ברירת מחדל בשום מקום**, אחרת ה-fallback לא נכנס לפעולה וכל ערכה מושפעת. זה בדיוק מה שקרה בניסיון הראשון: ברירת מחדל שנקבעה ב-``:root[data-theme-type="custom"]`` שינתה את ה-``:hover`` גם בערכות שלא הצהירו, והורידה אותן מניגודיות 4.81 ל-1.00. ל-``:hover`` נדרש כלל נפרד כי ``[data-theme="custom"] a:hover`` ספציפי יותר. ראו :ref:`theme-variables-override-hook`.
- **וו דריסה לערכה בודדת (הצעות החיפוש הגלובלי).** אותו שורש, ברכיב אחר: ההצעות מרונדרות ב-``global_search.js`` כאלמנטי ``<a>``, ורקע התיבה הוא ``--solid-surface-bg`` שנשאר לבן בכל ערכה — ולכן ``[data-theme="custom"] a`` צובע טקסט בצבע המותג של הערכה על רקע שאינו שלה. נמדד בדפדפן על הדף המרונדר: ערכה שה-``--primary`` שלה לבן מקבלת ניגודיות 1.00, כלומר טקסט בלתי נראה עד שמעבירים עליו עכבר. הווו נבנה באותה צורה בדיוק — ``var(--search-suggestion-text-override, <הערך שנצבע היום>)`` — אבל כאן **שלושה** כללים ולא שניים, כי ל-``:focus-visible`` יש ערך משלו: ``.search-suggestion:focus-visible`` הוא (0,2,0) ומנצח כבר היום את כלל ה-``<a>`` שהוא (0,1,1), ולכן נצבע ב-``--suggestions-text`` ולא ב-``--primary``. **סדר הכללים אינו שרירותי:** ``:hover`` ו-``:focus-visible`` שווים בספציפיות (0,3,0), ולכן כלל ה-``:hover`` נכתב אחרון — כך המצב המשולב נשאר ``--primary-dark``, מה שנצבע שם היום. ``tests/services/test_theme_variables_search_suggestion_hook.py`` נועל את הסדר הזה. ראו :ref:`theme-variables-search-suggestion-hook`.
- **וו דריסה לערכה בודדת (בלוקי הקוד בדפדפן הריפו).** בערכה מיובאת, ``markdown-preview.css`` צובע את המעטפת של תצוגת ה-Markdown ב-``--bg-tertiary``, את בלוק הקוד ב-``--code-bg`` ואת הגבול שלו ב-``--border-color`` (דרך ``--md-preview-border``, ראו בהמשך). כל אחד מהם נגזר ממפתח אחר של VS Code, וכשהשלושה יוצאים באותו צבע — כמו ב-Cobalt Next — הבלוק נבלע בטקסט שסביבו. ``--code-bg`` עצמו לא נדרס, כי הוא צובע גם רכיבי קוד אחרים; במקומו שני טוקנים חדשים, ``--repo-md-code-block-bg-override`` ו-``--repo-md-code-block-border-override``. **הם נקראים בכלל הקיים** ``[data-theme="custom"] .markdown-preview-content pre`` (ו-``shared:``), ולא בכלל חדש עם ``[data-theme-type="custom"]``: זה הכלל שצובע היום את הבלוק בערכה מיובאת, (0,2,1) מול (0,1,1) של הכלל הכללי, ובורר זהה פירושו מפל זהה לערכה שאינה מצהירה. הגבול נקבע ב-``border-color`` ולא ב-``border``, והעובי והסגנון נשארים של הכלל הכללי. ראו :ref:`theme-variables-repo-md-code-block-hook`.
- **וו דריסה לערכה בודדת (הטקסט בכפתורי primary).** כפתור primary שהוא ``<a>`` נצבע בערכה מיובאת דרך ``[data-theme="custom"] a`` שב-``dark-mode.css``, אותו שורש של ווי האוספים והחיפוש שמעל. בנוסף, ``.file-primary-action`` ב-``view_file.html`` צובע ב-``--primary`` את "ערוך" ו"העתק קוד", ובלוק ``primary-btn-states-custom-type`` ב-``base.html`` צובע בו, ב-``!important``, את מצבי הפוקוס, הלחיצה וההשבתה של כל כפתור primary, ואת כל כפתורי ה-primary בערכה משותפת. ``--btn-primary-text-override`` נקרא בכל אחד מהם, עם fallback לערך שהוא צבע עד היום. בכללים הקיימים הטוקן נקרא בלי לשנות את הבורר. לקישורים נוספו ב-``dark-mode.css`` שני כללים, רגיל ו-``:hover``, והבוררים שלהם הם הבוררים של כללי הקישורים עצמם עם ``:where(.btn-primary)``. ``:where()`` אינו מוסיף ספציפיות, והכללים כתובים מיד אחרי כללי הקישורים, ולכן הם חלים בדיוק במקום שבו כללי הקישורים צובעים היום, וכלל ספציפי יותר ממשיך לנצח. **לא** ``[data-theme-type="custom"]``, בכוונה: סנכרון הערכה בין טאבים (``initThemeCrossTabSync`` ב-``base.html``) מחליף את ``data-theme`` לערכה מובנית שנבחרה בטאב אחר ומשאיר את ``data-theme-type``, וכלל שנשען עליו היה ממשיך לחול בטאב הזה על הערכה המובנית. ``tests/services/test_theme_variables_btn_primary_text_hook.py`` נועל את החוזה. ראו :ref:`theme-variables-btn-primary-text-hook`.
- **ווי דריסה לערכה בודדת (ערכה מיובאת בהירה).** כל ערכה מיובאת מקבלת את העיצוב של הערכות הכהות, וזה נשאר כך בכוונה: אין סימון של "ערכה מיובאת בהירה", ואין כללים בהירים שחלים עליה. כמה רכיבים צבועים שם בצבעים קבועים לרקע כהה, ובערכה מיובאת בהירה הם לא נראים: ``.form-field`` ב-``file-editor.css`` (השדות בעמודי העריכה וההעלאה), שדות הסינון ב-``files.html`` (צבועים רק ב-``style`` שבתגית, ולכן הווו נקרא שם), ``.timeline-item``, ``.timeline-group``, ``.timeline-badge-*`` ו-``.status-*`` בבלוק ה-``<style>`` של ``dashboard.html``, הגבול של ``.md-search-capsule`` ב-``md_preview.html``, ``.workspace-btn`` ב-``base.html``, ``.btn-switch-editor`` ו-``.btn-editor-clip`` ב-``codemirror-custom.css``, ``.md-toolbar-trigger`` ב-``markdown-toolbar.css``, ``.editor-toolbar``, ``.search-capsule``, ``.icon-btn``, ``.search-count``, ``.divider``, ``.fullscreen-btn`` ו-``.meta-item`` ב-``view_file.html``, והשדות וה-``.glass-card`` הפנימיים ב-``settings.html`` וב-``settings_push_debug.html`` (צבועים רק ב-``style`` שבתגית, ולכן הווו נקרא שם). כל אחד מהם קורא וו דריסה **בכלל שצובע אותו היום**, עם fallback לערך שנצבע בו, ובלי לשנות את הבורר — כך ערכה שאינה מצהירה, והתצוגה המקדימה של ערכה מובנית, זהות למה שהיו, והכללים של Rose Pine Dawn לאותם רכיבים ממשיכים לגבור בספציפיות. **חריג אחד בצורה, לא בעיקרון:** ל-``.workspace-btn`` אין גבול (``border: none``), ווו שמקבל רק צבע אינו יכול להוסיף כזה בלי להגדיל את הכפתור בכל ערכה. לכן המסגרת שלו היא ``box-shadow`` שקורא משתנה ביניים בלי fallback, ``--workspace-btn-ring``: כשהווו אינו מוגדר, המשתנה לא תקף ו-``box-shadow`` נופל ל-``none`` (W3C css-variables-1, סעיף 3.1; ההערה מעל הכלל ב-``base.html``). משתנה הביניים אינו ברשימה הלבנה, בכוונה. ``tests/services/test_theme_variables_light_import_hooks.py`` נועל את החוזה. ראו :ref:`theme-variables-light-import-hooks`.
- **ווי דריסה לערכה בודדת (צבעי המסמך).** בתצוגת ה-Markdown ובתצוגה החיה ערכה מיובאת מבדילה בין חלקי המסמך רק ב-``--text-primary`` וב-``--text-secondary``, ולתצוגה המרונדרת של VS Code אין מפתח לכותרות ולהדגשה — גם שם הן ב-``editor.foreground``. ``--md-heading-color-override``, ``--md-subheading-color-override``, ``--md-strong-color-override``, ``--md-inline-code-color-override`` ו-``--md-blockquote-border-override`` נותנים לערכה בודדת לבחור צבעים בבלוק ``variables``. הקוד בשורה והציטוט קוראים את הווו **בכלל שצובע אותם היום** ב-``md-content-colors.css``. לכותרות ולהדגשה אין כלל כזה במסמך. הכותרות נצבעות בכלל ה-Typography של ``dark-mode.css``, שחל על כל כותרת באתר, ולכן נוסף להן כלל שחל רק בתוך ``#md-content`` בערכה מיובאת או משותפת, (1,1,1) מול (0,1,1), עם fallback ל-``--text-primary`` של אותו כלל — כותרות הממשק לא זזות. ההדגשה יורשת היום את צבע הטקסט שסביבה, ולכן גם לה נוסף כלל באותם בוררים, שקורא את הווו עם fallback ל-``inherit``. ``tests/services/test_theme_variables_md_document_colors_hook.py`` נועל את החוזה, ו-``tests/test_md_document_colors_hook_browser.py`` מודד את שתי התצוגות. ראו :ref:`theme-variables-md-document-colors-hook`.
- **ווי דריסה לערכה בודדת (שם הקובץ ותיאורו).** בכרטיס הקובץ בעמוד הקבצים ובראש תצוגת הקוד, ה-Markdown וה-HTML, ערכה מיובאת צובעת את שם הקובץ בכלל הכותרות של ``dark-mode.css`` ואת התיאור בכלל הפסקאות שם, והשורות, הגודל והתאריכים בכרטיס יורשים את צבע הטקסט. ``--file-name-color-override``, ``--file-description-color-override`` ו-``--file-card-meta-color-override`` נקראים בכללים חדשים ב-``dark-mode.css``, מיד אחרי כללי ה-Typography, על class שנוסף לאלמנט בכל תבנית: ``.file-name-text``, ``.file-description-text`` ו-``.file-card-meta``. בכרטיס האלמנטים זוהו עד היום רק ב-``data-testid``, שאינו hook ל-CSS, ולכן נוסף להם class. בתצוגת ה-HTML השם הוא חלק מכותרת עם תחילית, וה-class נמצא על ``span`` שעוטף רק אותו. השם עצמו הוא ``<bdi>`` בתוך האלמנט (הפילטר ``file_name``, :ref:`markdown-auto-dir`), והצבע עובר אליו בירושה. הבורר (0,2,0) גובר על כללי ה-Typography (0,1,1), וה-fallback הוא הצבע שהם נותנים: ``--text-primary`` לשם, ``--text-secondary`` לתיאור, ו-``inherit`` למטא. ``tests/services/test_theme_variables_file_name_hook.py`` נועל את החוזה, ו-``tests/test_file_name_colors_hook_browser.py`` מודד את ארבעת העמודים. ראו :ref:`theme-variables-file-name-hook`.
- **הקובץ המשותף של תצוגת ה-Markdown, וטוקני הרכיב שלו.** ``markdown-preview.css`` נטען בדפדפן הקוד וגם בעמוד הקבצים, לכל משתמש, בכרטיסים המרונדרים של החיפוש הגלובלי — של "תיעוד" (:ref:`global-search-docs`) ושל קבצי Markdown (:ref:`global-search-excerpt`). כל עמוד שטוען אותו יורש מ-``base.html``, אבל רק דפדפן הקוד טוען את ``repo-browser.css``, ורק שם מוגדרים ``--border-color`` ו-``--accent-blue``, בפלטה שב-``:root`` שלו. כלל משותף שקרא אותם ישירות נראה תקין בדפדפן הקוד בלבד: בעמוד הקבצים הקישורים יצאו בצבע הטקסט והגבולות ב-``currentColor`` (נמדד בדפדפן). לכן הקובץ מצהיר על ``.markdown-preview-container`` על טוקנים של הרכיב, ``--md-preview-border`` ו-``--md-preview-accent``, שקוראים את השניים עם fallback של אותה פלטה, והכללים המשותפים קוראים רק אותם. ההכרעה היא ירושה, כמו בתקדים של ``sticky-md-render.css`` שבהמשך: ``--border-color`` של ערכה מיובאת גובר בכל עמוד, ובעמוד שלא מגדיר אותו נכנסת הפלטה של דפדפן הקוד. **זה חריג מתועד לאיסור על HEX בקבצי רכיבים:** ה-fallback הוא עותק של הפלטה, ו-``tests/test_markdown_preview_tokens.py`` שומר שהוא שווה לערך שב-``:root`` של ``repo-browser.css``, ושכל טוקן שכלל משותף קורא מוגדר בכל עמוד שטוען את הקובץ — ב-``base.html`` או בקובץ עצמו. וו דריסה (``--*-override``) אינו מוגדר בשום מקום בכוונה, ולכן נקרא תמיד עם fallback. **מה נמדד ב-7.10.2026:** בדפדפן הקוד אין אף הבדל לפני ואחרי, בכל הערכות; ובערכה מיובאת אמיתית הכרטיס זהה לדפדפן הקוד, גם בדגימת פיקסל של המשטח.
- **חלון התזכורות של הבועה, וחלון הפרימיום — משטח של הערכה.** ``.notif-popover`` ב-``base.html`` הוא הכרטיס של הערכה (``--card-bg``) מונח על הרקע שלה (``--bg-primary``), כי בכמה ערכות הכרטיס חצי-שקוף וחלונית שצפה מעל תוכן חייבת להיות אטומה; הטקסט ``--text-primary`` והמסגרת ``--card-border``. כך ``.btn-primary`` ו-``.btn-secondary`` שבתוכו מקבלים את הצבעים של הערכה בלי כללים משלהם, וגם ערכה מיובאת עובדת בלי טוקן חדש: ``--card-bg`` שלה הוא ``editorWidget.background`` של VS Code, הצבע של החלונות הצפים שם. **שני חריגים.** Classic דורסת את הטוקנים על החלונית (``:root[data-theme="classic"] .notif-popover``), כמו ``.theme-picker__dialog``: לבן על הסגול שלה יוצא 3.6:1, ולכן החלונית בשמנת והכפתור הראשי ב-``--primary-dark``. וניגודיות גבוהה — שאין לה ``--card-bg`` — מצרפת את ``.notif-popover`` לרשימת המשטחים השחורים ב-``high-contrast.css``, יחד עם הקווים, רקע השורה ועיגול הפעמון, שבשאר הערכות הם ``color-mix`` של ``currentColor`` ושם לבנים מלאים. **עד דצמבר 2026 החלון היה משטח קשיח:** לבן, וכהה (``#2a2a3a``) רק תחת ``prefers-color-scheme: dark`` — לפי מצב הלילה של המכשיר ולא לפי הערכה — ולכן היו לו גם כלל לכפתור המשני (שיצא בחלון הבהיר לבן על לבן) וקו תחתון קבוע על שם הפתק. שניהם ירדו. מה שנשאר מאותה סיבה הוא כלל הקישור (``a.reminder-link``): קבצי הערכות צובעים ``<a>`` כאלמנט — ``[data-theme="high-contrast"] a`` בצהוב, בקו תחתון וב-``!important`` — ולכן הקישור בחלון בצבע של החלון ב-``!important``, בספציפיות שגוברת ממש על ``a``, ``a:hover`` ו-``a:focus`` של הערכות. ``tests/test_sticky_reminders_link_color.py`` גוזר את היריבים מקבצי הערכות, ו-``test_the_panel_takes_the_theme_colours`` ב-``tests/test_sticky_reminders_polling_browser.py`` מודד בדפדפן את הרקע ואת הניגודיות של כל טקסט ושל שני הכפתורים בכל ערכה מובנית ובשתי ערכות מיובאות. **חלון אישור המחיקה של פתק חולק את המשטח הזה, וגם את הפריסה** (``.sticky-confirm-card``, בבורר מקובץ עם ``.notif-popover`` — גם בדריסה של Classic וגם ב-``high-contrast.css``; והכותרת, השורה של הפתק, הקווים והכפתורים, כל אחד בבורר מקובץ עם המקבילה שלו בחלון התזכורות, כך ששינוי באחד משנה את שניהם), ולכן הוא חריג מוצהר לפסקה על Sticky Notes שלמטה (הכרעת המשתמש, דצמבר 2026): הנייר של הפתק ובורר הצבע נשארים קשיחים, וחלון השאלה הוא של הערכה. מה שייחודי לו — הצבע של כפתור המחיקה ולמה אין בו ``<p>`` — :ref:`sticky-notes-delete-ui`, ו-``test_the_delete_dialog_takes_the_theme_colours`` ב-``tests/test_sticky_note_delete_confirm_browser.py`` מודד אותו בכל ערכה מובנית ובארבע ערכות מיובאות אמיתיות. **וכך גם חלון התיאור בעמוד האוספים** (``.desc-dialog-card``, ``openDescriptionModal`` ב-``collections.js``): אותם בוררים מקובצים, והשורה בו היא שם הקובץ, שנושא ``file-name-text`` ולכן נצבע בווו של שם הקובץ (:ref:`theme-variables-file-name-hook`). עד דצמבר 2026 הוא היה ``.collection-modal`` — לבן קבוע בערכה מיובאת, בזמן ש-``dark-mode.css`` צובע את הכותרת והפסקה בצבעי הערכה — ובערכה מיובאת כהה הטקסט כמעט לא נראה. ``test_the_description_window_takes_the_theme_colours`` ב-``tests/test_collection_description_dialog_browser.py`` מודד אותו באותן ערכות. **שאר החלונות של עמוד האוספים** (אוסף חדש, תיקייה חדשה, בחירת אייקון) עדיין ``.collection-modal``, ובערכה מיובאת כהה יש בהם אותה בעיה. **וגם חלון השיתוף** (``.share-link-card``, ``share-link.js``, בעמוד הקובץ, בתצוגת ה-Markdown ובתצוגת הדפדפן): אותם בוררים מקובצים — המשטח, Classic, ניגודיות גבוהה, הכותרת והעיגול, השורה (שם הקובץ והתצוגה שהקישור פותח), הקווים והכפתורים; הפריסה ב-``share-link.css``. עד דצמבר 2026 הוא היה ``#1f2a44`` קבוע עם טקסט לבן, בשני עותקים. שני הכפתורים בו ``btn-secondary`` ולא ``btn-primary``, כמו בחלון המחיקה: ``btn-primary`` של ערכה מיובאת הוא ``button.background`` ו-``button.foreground`` של VS Code, וב-Cobalt Next זה לבן על ``#5fb3b3`` — 2.45:1 (נמדד ב-21.12.2026 בחלון עצמו, לפני ההחלפה). הצבעים האלה הם טוקנים של הערכה ב-``:root`` (``--btn-primary-bg``, ``--btn-primary-color``), ולא של החלון. ``test_the_share_dialog_takes_the_theme_colours`` ב-``tests/test_share_link_dialog_browser.py`` מודד אותו בכל ערכה מובנית ובארבע ערכות מיובאות, אחרי שה-``transition`` של ``.btn`` נגמר (באמצע המעבר נמדד צבע ביניים).
- Split View ו‑Markdown Enhanced משתמשים ב‑``--split-*`` ו‑``--md-*`` בהתאמה – הוסיפו טוקן לפני שמוסיפים Class חדש.
- Sticky Notes (גם אלה שבעמוד הבית, יחד עם כפתורי הנייר והחוט שלו — :ref:`webapp-home`), Reader Modes (`md_preview.html`) וה‑``theme_preview.html`` הם חריגים שנשארים Hardcoded כדי לשמור על תצוגת Preset.  
- **הכיוון ההפוך, וזה מה שהסעיף הזה לא אמר עד היום: משטח קשיח לא רק נמנע מ-**\ ``var()``\ **— הוא חייב לספק ערך לכל טוקן שכל רכיב שמוצג בתוכו קורא.** האיסור למעלה מכסה את מה שהמשטח עצמו מצהיר, ולא את מה שיושב בתוכו. רכיב משותף שמרונדר על משטח קשיח ממשיך לקרוא טוקני ערכה — והם נבחרו לרקע אחר לגמרי, כלומר צבע שגוי בדיוק במידה שהרקע לא השתנה. **קובץ CSS משותף אינו מספיק כאן**, וההיסק "זה אותו קוד ולכן זה נראה אותו דבר" נכון למבנה ולמידות ושגוי לצבע.

  התקדים: ``sticky-md-render.css`` (העיצוב של מנוע הפתק, שעבר מ-``sticky-notes.css`` בנובמבר 2026, :ref:`sticky-notes-md-engine-css`) מצהיר על ``--sticky-mark-bg``/``--sticky-mark-line``/``--sticky-mark-ink`` עבור ``.sticky-md-mark``, ועל ששת הטוקנים של הבלוק המתקפל — ``--details-bg``, ``--details-border``, ``--details-hover``, ``--summary-bg``, ``--summary-color``, ``--summary-arrow-color`` — שכולם בבעלות ``markdown-enhanced.css``. ההצהרות יושבות על ``.sticky-note``, וההכרעה היא **ירושה ולא ספציפיות**: הצהרת הערכה יושבת על ``<html>``, ולכן האב הקרוב מנצח בתת-העץ ואין צורך ב-``!important``. **ומשטח שני בתוך הפתק:** הגוף של תגובה בשרשור (``.sticky-thread-comment-body`` ב-``sticky-notes.css``) יושב על כרטיס צבעוני, ובניגודיות גבוהה על כרטיס שחור, ולכן הוא מצהיר שוב על טוקני הדיו ועל ``--summary-*`` ו-``--details-*`` בערכים שעומדים על הכרטיס (:ref:`sticky-notes-threads-markdown`). ‏``--sticky-mark-ink`` קיים בגלל זה: המרקר יושב על הרקע הוורוד שלו, ולכן הוא אינו קורא את ``--note-ink`` שהכרטיס מחליף. (‏``.sticky-md-mark`` כן צריך אותו, אבל מסיבה אחרת לגמרי — שם קיימים כללי ערכה שמכוונים ל-``mark`` **כאלמנט**.)

  **ומה שנמדד, כי בלי מדידה זה נראה תקין:** לפני התיקון יצא הטקסט בגוף הבלוק בניגוד של 1.09:1 בערכה מיובאת כהה, והחץ 2.09:1 **גם בערכה בהירה**. ‏``--summary-bg`` הוא גרדיאנט, ולכן הוא נוחת ב-``background-image`` ו-``background-color`` נשאר ``transparent`` — כלומר בדיקה שמודדת רק ``background-color`` עוברת גם על הקוד השבור. **צבע על משטח כזה נמדד בדגימת פיקסל.**

  **ומקרה שני של כללי ערכה שמכוונים לאלמנט — הקישור, ושם** ``!important`` **לבדו אינו מספיק.** קישור בפתק (``.sticky-md-link``) צבוע ב-``--note-link``, שמוצהר על ``.sticky-note`` כמו הדיו. היריבים הם ``[data-theme="…"] a`` ו-``a:hover`` ב-``dark-mode.css``, ו-``[data-theme="high-contrast"] a``, ``a:hover`` ו-``a:focus`` ב-``high-contrast.css`` — והאחרונים הם ``!important`` בעצמם. בין שתי הצהרות ``!important`` מאותו מקור מכריעה הספציפיות (CSS Cascade 5, סעיף 6.1), ולכן הפתרון של ``.sticky-md-mark`` — ``!important`` על מחלקה אחת, (0,1,0) — מנצח את כללי ``dark-mode.css`` ומפסיד ל-(0,1,1) של High Contrast: בבדיקה חד-פעמית ב-12.10.2026 נקרא ``getComputedStyle`` של קישור כזה בכרומיום 141, והוא נשאר צהוב. לכן הכלל בפתק כותב ``.sticky-note`` לפני המחלקה, ול-``:hover`` ול-``:focus`` יש בורר משלהם, כדי לעלות על (0,2,1) **ממש, ולא בשוויון**: ``note_board.html`` ו-``repo/base_repo.html`` טוענים את ``sticky-md-render.css`` (שבו כללי הקישור, צמוד לפני ``sticky-notes.css``) לפני קבצי הערכות, ו-``md_preview.html`` אחריהם, כך שבספציפיות שווה התוצאה הייתה תלויה במשטח. באותה בדיקה עלו גם שתי דליפות של מצב הריחוף שאינן ``color``: ``a:hover`` של ``dark-mode.css`` מוריד את ה-``opacity``, ו-``text-decoration`` של High Contrast הוא קיצור ``!important`` שמאפס גם את ``text-decoration-thickness`` — ולכן הקו המתעבה בריחוף צריך ``!important`` משלו. ``tests/test_sticky_notes_link_color.py`` גוזר את כללי ה-``a`` מקבצי הערכות ודורש שכל אחד מהם יפסיד בפתק, בחשיבות ובספציפיות.
- **מלכודת ספציפיות ב-**\ ``transition``\ **, שכל רכיב חדש נתקל בה.** ``dark-mode.css`` מגדיר ``transition`` על ``[data-theme="dark"] *`` (וכן ``dim``, ``nebula``, ``custom`` ו-``shared:``). הספציפיות של ``[attr] *`` שווה לזו של מחלקה יחידה, והקובץ נטען אחרי בלוק ``extra_css`` שבתבנית — ולכן כלל ``transition`` שנכתב על מחלקה אחת בקובץ רכיב **נדרס בשקט בכל הערכות הכהות**, וההנפשה פשוט לא רצה. הכשל שקט לחלוטין: אין שגיאה, ובדיקה בערכה בהירה עוברת. הפתרון שבשימוש ב-``toast.css`` הוא חזרה על שם המחלקה (``.ck-toast.ck-toast``), שמעלה את הספציפיות בלי ``!important``. אותו טיפול נדרש גם לכלל ה-``prefers-reduced-motion`` של הרכיב, שאחרת נדרס באותה דרך.
- **מלכודת קופסת גלילה ב-**\ ``overflow-x: hidden``\ **, שמשביתה כל אלמנט צמוד.** למניעת גלילה לרוחב כותבים ``overflow-x: clip``, ולא ``hidden``. לפי CSS Overflow 3, ``hidden`` בציר אחד הופך את הציר השני ל-``auto``, ולכן המיכל נעשה קופסת גלילה גם כשהוא אף פעם לא גולל, כי הגובה שלו הוא גובה התוכן. לפי CSS Position 3, ``position: sticky`` נצמד לקופסת הגלילה הקרובה, ולכן אלמנט צמוד בתוך מיכל כזה נגלל עם העמוד ולא נצמד — בלי שום שגיאה. ``clip`` חותך לרוחב בדיוק אותו דבר בלי להפוך את המיכל לקופסת גלילה, ואת ``hidden`` כותבים לפניו כנפילה-לאחור לדפדפן שאינו מכיר ``clip``. כך היו שבורים הסרגלים הצמודים בתצוגת קובץ, בתצוגת Markdown ובבונה הערכות, בגלל ``.main-content, .container`` ב-``base.html``; ומאותה סיבה ``global_search.css`` כותב ``clip`` ב-``.search-and-filters .filters-row``. **ושני דברים שבאים עם אלמנט שבאמת נצמד:** יעד שגוללים אליו עם ``block: 'start'`` — עוגן, תוכן עניינים — צריך ``scroll-margin-top`` בגובה הסרגל בזמן שהסרגל צמוד, אחרת הוא נוחת מתחתיו (ב-``md_preview.html`` הגובה נמדד ומפורסם כ-``--md-toolbar-h``, כי בטלפון הסרגל נשבר לכמה שורות, והרווח חל רק באותו תנאי שבו הסרגל נצמד — ראו בהמשך, הצמדה רק בזמן חיפוש); ופריט grid צמוד נע — נמדד בכרומיום — בתוך כל מיכל ה-grid ולא רק בתוך התא שלו, ולכן כשהעמודות נערמות הוא עלול לגלוש על הפריט שמתחתיו (ב-``theme_builder.html`` ההצמדה מבוטלת ב-``@media`` שבו הפריסה נערמת). ואת העמוד עצמו גולל ``body`` ולא החלון, וקוד שמניח אחרת לא עושה כלום — ראו Issue #3534. **והמעבר ל-**\ ``clip``\ **משחרר גם את מה שהמיכל חתך עד אז, ולא רק אלמנטים צמודים:** החלוניות של התפריטים בסרגל העליון נחתכו עד אז בתוך ``.navbar > .container``, ואחרי המעבר יצאו מתחת לסרגל אל מעל התוכן — ונפלו לשכבה שמתחת לתוכן (ראו בהמשך, ``z-index`` על אלמנט שאינו ממוקם). לכן אחרי שינוי כזה בודקים גם רכיבים צפים שבתוך המיכל, לא רק את מה שצמוד.
- ``z-index`` **על אלמנט שאינו ממוקם — מת; והורה שיוצר הקשר ערימה כולא בתוכו את ה-**\ ``z-index``\ **של הילדים.** לפי MDN, ``z-index`` חל על אלמנט ממוקם (``position`` שאינו ``static``) ועל פריטי flex ו-grid, ו-``transform`` או ``backdrop-filter`` שאינם ``none`` יוצרים הקשר ערימה, שרק בתוכו יש משמעות ל-``z-index`` של הצאצאים. ``.navbar`` שילב את שלושתם: ה-``z-index`` נשאר עליו מהימים שבהם היה צמוד (#559 הסיר את ההצמדה), ומאז שהוא ``static`` הערך מת; וה-``transform`` וה-``backdrop-filter`` שלו כלאו בתוכו את חלוניות הקיצורים והאפקטים. ``.main-content`` ממוקם עם ``z-index`` משלו ולכן מצויר מעל הסרגל, וכל חלק של חלונית שיצא מתחת לסרגל נראה — אבל הנגיעה בו הלכה לתוכן. **הפתרון אינו להרים את הסרגל לתמיד:** כפתורים וחלונות צפים שבתוך ``.main-content`` — ``#toggleBookmarksBtn`` בתצוגת קובץ, וחלונות שנפתחים על כל המסך — נשענים על כך שהסרגל מתחתם, ונמדד שהרמה קבועה מסתירה אותם בראש העמוד. במקום זה הסרגל עולה רק בזמן שאחד התפריטים שלו פתוח (``.navbar:has(...)`` ב-``base.html``), והמצב נקרא מה-``.active`` שמציג את התפריט ולא מדגל נפרד. תפריט צף חדש בסרגל נכנס לרשימה שם, ו-``tests/test_navbar_and_search_bars_css.py`` שומר עליה. ובאותו תיקון: חלונית האפקטים מעוגנת ב-``left`` ולא ב-``inset-inline-end``, כי ל-``.fun-mode-dropdown`` יש ``direction: ltr`` משלו, וצד לוגי מתורגם לפי הכיוון של האלמנט עצמו — כלומר ל-``right``, שפתח אותה אל מחוץ למסך.
- **הצמדה רק בזמן חיפוש.** הכלי הוא ``:has()`` עם ``:placeholder-shown``. סרגל חיפוש שצמוד תמיד מסתיר את ראש התוכן לאורך כל הגלילה, וחיפוש אינו שכיח מספיק כדי להצדיק את זה. לכן ``.editor-toolbar`` נצמד רק תחת ``.editor-toolbar:has(#codeSearchInput:not(:placeholder-shown))`` (ב-``view_file.html``), ו-``.md-editor-toolbar`` באותה צורה עם ``#mdSearchInput`` (ב-``md_preview.html``) — כלומר רק כשיש טקסט בתיבה — ובלי חיפוש הם נגללים עם העמוד. שני דברים שהתנאי נשען עליהם: לתיבה חייב להיות ``placeholder``, כי בלעדיו ``:placeholder-shown`` לעולם לא מתקיים והסרגל היה נצמד תמיד; ו-``:placeholder-shown`` מתעדכן גם כשהקוד מרוקן את התיבה (``input.value = ''``) — נמדד, ולכן ✕ משחרר את הסרגל בשתי התצוגות. דפדפן שאינו מכיר ``:has()`` מדלג על הכלל כולו, והסרגל פשוט לא נצמד.
- **ההודעה "אין חיבור לשרת" (``offline-notice.css``) — צבעים קבועים, וזהים בכל הערכות, בכוונה.** כהות, בהירות, מיובאות וניגודיות גבוהה מקבלות את אותו רקע, גבול וטקסט, ולכן הם לא נגזרים מטוקנים של הערכה (הכרעת המשתמש). הבדיקה שלפני Merge, שמחפשת HEX קשיחים, תמצא אותם בקובץ הזה — זה צפוי, ולא מחליפים אותם בטוקנים. שני דברים שומרים על הצבע הקבוע: **בלי** ``<p>`` **ובלי** ``<button>`` **בתוך ההודעה**, כי קבצי הערכות צובעים את שניהם לפי סוג האלמנט; **והמחלקה הכפולה** (``.ck-offline.ck-offline``), מאותה מלכודת ספציפיות של ``transition`` שלמטה: עם מחלקה אחת ההודעה מופיעה בערכה כהה או מיובאת במקום, בלי תנועה. היא נשארת ``transition`` ולא ``animation`` (בשונה מהכלל של ``AnimUtils``), כי כשהחיבור נופל שוב בזמן שההודעה יוצאת, היא חוזרת מהמקום שבו היא נמצאת ולא קופצת. ``tests/test_offline_notice_browser.py`` מודד את הצבעים בכל ערכה מובנית ומיובאת, ואת התנועה בערכה כהה ומיובאת — עם ריצת בקרה בלי המחלקה הכפולה, בסדר הטעינה של ``base.html``. מה ההודעה ומתי היא מופיעה: :ref:`sticky-notes-offline-notice`.
- ``toast.css`` מגדיר את משפחת ``--ck-toast-*`` (Level 3), ונטען רק בעמודים שמציגים טוסט (``window.ckToast`` מ-``toast.js``) — ולא ב-``base.html``. מרחב השמות שלו נפרד מ-``.notification`` בכוונה: ``bookmarks.css`` ו-``multi-select.css`` מגדירים את הסלקטור ההוא בשניהם, עם ערכים סותרים. את ערכי הרקע והטקסט הוא מעתיק מ-``bookmarks.css`` במקום לגזור אותם מ-``--bg-secondary``; הגזירה נבדקה ונפסלה כי ב-Classic היא יורדת מתחת ליחס הניגודיות הנדרש.
- `global_search.css` הינו דוגמה מצוינת לרכיב Component Tokens – כאשר מוסיפים תכונה חדשה (למשל badge נוסף) המשיכו את התבנית שם.  
- Collections / Split View / Markdown Enhanced מוזכרים בדף זה כדי שמפתחים ידעו להצליב בין הרכיבים ולזהות אילו טוקנים משותפים.

קישורים ונספחים
----------------

.. seealso::

   - ``webapp/FEATURE_SUGGESTIONS/css_refactor_plan.md`` – רשימות טוקנים מלאות לפי קובץ.
   - ``FEATURE_SUGGESTIONS/css_refactor_plan.md`` – תקציר עסקי ובדיקות QA.
   - ``FEATURE_SUGGESTIONS/theme_matrix.md`` – טבלת כיסוי טוקנים מקוצרת.
   - ``webapp/FEATURE_SUGGESTIONS/webapp_theme_palettes.md`` – פירוט צבעים וערכי Markdown.
   - ``webapp/templates/base.html`` – בלוק ה‑``<style>``: מקור כל ה‑Primitives ו‑``:root[data-theme]``, קביעת ``data-theme`` מוקדמת, וה‑Theme Wizard.
   - ``webapp/static/css/dark-mode.css`` – שימוש בטוקנים עבור רכיבי Dark/Dim/Nebula.
   - ``webapp/static/css/high-contrast.css`` – טוקני הבסיס של High Contrast, ובנוסף התאמות פוקוס/Outline. שאר הטוקנים שלה מושלמים ברמת הרכיב.
   - ``webapp/static/css/global_search.css``, ``split-view.css``, ``bookmarks.css``, ``collections.css``, ``toast.css`` – דוגמאות מעשיות לטוקנים.
   - Issue #2097 – מפרט Theme Builder (טוקנים במיקוד, UI/Backend/API, נגישות ו‑Reset flow).

לשאלות תיעוד/Testing יש לפנות לערוץ Frontend או לפתוח Issue חדש עם קישור לדף זה. הקפידו לעיין גם ב‑`FEATURE_SUGGESTIONS/css_refactor_plan.md` לפני שינויים רוחביים בקוד.
