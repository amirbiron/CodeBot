:summary: רפרנס ה-API של ה-WebApp: ה-endpoints, זרימת האימות מול Telegram, מבנה התשובה, וקודי השגיאה הנפוצים.

WebApp API Reference
====================

Endpoints
---------

.. list-table:: Endpoints
   :header-rows: 1

   * - Endpoint
     - Method
     - תיאור
     - דורש אימות
     - Request Body
     - Response
   * - ``/``
     - GET
     - דף הבית
     - ❌
     - -
     - HTML
   * - ``/login``
     - GET
     - דף התחברות (Telegram Widget). ``next`` — נתיב בתוך האתר שחוזרים אליו אחרי ההתחברות; כל ערך אחר מתעלמים ממנו
     - ❌
     - -
     - HTML
   * - ``/auth/telegram``
     - GET, POST
     - אימות Telegram (hash verify). הווידג'ט של האתר מגיע ב-GET
     - ❌
     - GET: ``?id=…&first_name=…&auth_date=…&hash=…``, ולפניהם ``next``. ‏POST: אותם שדות כ-JSON, ו-``next`` בכתובת
     - Redirect ל-``next`` שבכתובת, או לדשבורד
   * - ``/api/markdown-editor/tidy``
     - POST
     - "תעשה סדר" בעורך הציבורי (:ref:`webapp-markdown-editor-tidy`)
     - ❌
     - ``{text}``
     - ``{ok, unchanged: false, text}``; כשאין מה לשנות — ``{ok, unchanged: true}``, בלי ``text``
   * - ``/api/markdown-editor/ai-use``
     - POST
     - ספירה של שימוש אחד, אחרי שהטקסט הוחלף בעורך
     - ❌
     - ``{}``
     - ``{ok, quota}``
   * - ``/logout``
     - GET
     - התנתקות
     - ✅
     - -
     - Redirect
   * - ``/dashboard``
     - GET
     - דשבורד
     - ✅
     - -
     - HTML
   * - ``/tools/code``
     - GET
     - Code Tools (Playground: עיצוב/בדיקות/הרצת קוד)
     - ✅
     - -
     - HTML
   * - ``/files``
     - GET
     - רשימת קבצים (סינון, חיפוש ודפדוף)
     - ✅
     - Query: ``?q=...&lang=...&category=...&sort=created_at_desc&cursor=...&repo=...``
     - HTML
   * - ``/file/<id>``
     - GET
     - צפייה בקובץ
     - ✅
     - -
     - HTML
   * - ``/download/<id>``
     - GET
     - הורדת קובץ
     - ✅
     - -
     - File Download
   * - ``/html/<id>``
     - GET
     - תצוגת HTML בטוחה
     - ✅
     - -
     - HTML (iframe)
   * - ``/md/<id>``
     - GET
     - תצוגת Markdown
     - ✅
     - -
     - HTML (rendered)
   * - ``/api/file/<id>/ask``
     - POST
     - "שאל את המסמך": שאלה למודל על הקובץ, פרימיום ואדמין (:ref:`md-ask`)
     - ✅
     - ``{"question": ...}``
     - JSON (מקומות במסמך, או ``found: false``)
   * - ``/svg/<id>``
     - GET
     - תצוגת SVG מרונדרת, עם החלפת רקע
     - ✅
     - -
     - HTML
   * - ``/raw_svg/<id>``
     - GET
     - ה-SVG הגולמי עבור ה-``<img>`` שבעמוד התצוגה
     - ✅
     - -
     - ``image/svg+xml``
   * - ``/api/sticky-notes/reminders/summary``
     - GET
     - סיכום מינימלי לבועה הקבועה (האם יש פתקים ממתינים, מונה, ובעוד כמה שניות לשאול שוב)
     - ✅
     - -
     - ``{"ok": true, "has_due": true, "count_due": 3, "next_in_seconds": 300}``
   * - ``/api/sticky-notes/reminders/list``
     - GET
     - רשימת פתקים ממתינים, כל אחד בשם שלו (``preview``: שם הפתק, ובלעדיו השורה הראשונה שלו — ``sticky_notes_target.note_label``) וקישור לעוגן
     - ✅
     - Query: ``?limit=20``
     - ``{"ok": true, "count": 3, "items": [{"note_id": "...", "file_id": "...", "preview": "...", "anchor_id": "h2-intro", "remind_at": "2026-09-20T09:00:00+00:00"}]}``
   * - ``/api/v1/announcements/active``
     - GET
     - ההכרזה הפעילה היחידה להצגה בבאנר (או ``null`` אם אין)
     - ✅
     - -
     - ``{"id": "...", "text": "...", "link": "/path"}`` או ``null``
   * - ``/api/sticky-notes/reminders/ack``
     - POST
     - סימון תזכורת כ־acknowledged (המשתמש פתח). ``remind_at`` הוא המועד שההתראה או החלונית נשאו: איתו האישור סוגר רק את המסמך שעדיין נושא את המועד הזה (תזכורת שנדרכה מחדש או נדחתה מאז עונה 404); בלעדיו — האישור אינו נקשר למועד; מחרוזת שאינה ISO ← ``400 invalid_remind_at``
     - ✅
     - ``{"note_id": "...", "remind_at": "2026-09-20T09:00:00+00:00"}``
     - ``{"ok": true}``
   * - ``/api/sticky-notes/note/<note_id>/reminder``
     - POST
     - קביעת תזכורת לפתק (קיצורי זמן/תאריך שעה)
     - ✅
     - ``{"preset": "1h"|"3h"|"24h"|"1w"|"today-21"|"tomorrow-09", "tz": "Asia/Jerusalem"}`` או ``{"at": "2025-11-15T09:00", "tz": "Asia/Jerusalem"}``
     - ``{"ok": true, "remind_at": "2025-11-15T07:00:00+00:00"}``
   * - ``/api/sticky-notes/note/<note_id>/snooze``
     - POST
     - דחיית תזכורת ב‑X דקות
     - ✅
     - ``{"minutes": 60}`` — מספר שלם בין 1 ל‑1440, ברירת מחדל 60; טיפוס אחר ← ``400 Invalid minutes``, גוף שאינו אובייקט ← ``400 invalid_payload``
     - ``{"ok": true, "remind_at": "..."}``
   * - ``/api/sticky-notes/note/<note_id>/archive``
     - POST
     - העברת פתק לארכיון, מכל יעד (:ref:`sticky-notes-archive`). פתק בלי שם דורש ``title`` (בלעדיו ← ``400 title_required``); שם ארוך מהתקרה נדחה ולא נחתך (``400 title_too_long`` עם ``max``). ארכיון מלא ← ``409 archive_quota_exceeded`` עם ``max``, וספירה שנכשלה ← ``409 note_quota_unknown``. פתק שאינו של המשתמש ← ``404 note_not_found``; פתק שכבר בארכיון ← ``200`` עם ``already_archived: true``, בלי כתיבה. השרשורים הפתוחים של הפתק נסגרים; ``threads_resolved: null`` אומר שהסגירה נכשלה, וההעברה עצמה נשארת
     - ✅
     - ``{"title": "..."}`` — אופציונלי; גוף שאינו אובייקט ← ``400 invalid_payload``
     - ``{"ok": true, "already_archived": false, "note": {...}, "threads_resolved": 1}``
   * - ``/api/sticky-notes/note/<note_id>/board``
     - POST
     - העברת פתק ללוח אחר של המשתמש — פתק לוח, או פתק מהארכיון (:ref:`sticky-notes-move-board`). שם שתפוס בלוח היעד מקבל סיומת "(2)", "(3)"..., והתשובה מחזירה את השם הסופי ו-``title_changed``. המיקום, הגודל ו-``mode`` של פתק חדש; ``updated_at`` לא זז. ``board_id`` שאינו מחרוזת או אינו מזהה ← ``400 invalid_board_id``; ``position`` / ``size`` שאינם אובייקט ← ``400 invalid_position`` / ``400 invalid_size``; פתק על קובץ או בריפו ← ``400 not_a_board_note``. פתק או לוח שאינם של המשתמש ← ``404 note_not_found`` / ``404 board_not_found``; כשל של המסד בקריאת הלוח ← ``500``. אותו לוח ← ``200`` עם ``already_on_board: true``, בלי כתיבה. לוח מלא ← ``409 board_full`` עם ``max``; בהחזרה מהארכיון גם תקרת המשתמש ← ``409 note_quota_exceeded`` עם ``max``; ספירה שנכשלה ← ``409 note_quota_unknown``. הפתק השתנה בין הקריאה לכתיבה ← ``409 note_archived`` / ``409 note_moved_elsewhere``; שם פנוי לא נמצא ← ``409 title_unavailable``; הכתיבה לא תפסה פתק שעדיין במקור (נתון פגום) ← ``409 move_not_applied``. שינוי שם בזמן ההעברה אינו נדרס: השם העדכני הוא שנכתב, ו-``title_changed`` אומר רק אם השם קיבל סיומת
     - ✅
     - ``{"board_id": "...", "position": {"x": 120, "y": 120}, "size": {"width": 494, "height": 380}}`` — ``position`` ו-``size`` אופציונליים; גוף שאינו אובייקט ← ``400 invalid_payload``
     - ``{"ok": true, "already_on_board": false, "note": {...}, "board": {"id": "...", "name": "..."}, "title_changed": false}``; כשהפתק כבר בלוח — ``{"ok": true, "already_on_board": true, "board": {...}}``, בלי ``note`` ובלי ``title_changed``
   * - ``/api/sticky-notes/archive``
     - GET
     - כרטיסי עמוד הארכיון — מהחדש לישן לפי זמן ההעברה, **בלי גוף הפתקים**. ``max`` היא התקרה שחלה על המשתמש, או ``null`` לאדמין. שאילתה שנכשלה ← ``500``, ולא רשימה ריקה
     - ✅
     - -
     - ``{"ok": true, "notes": [{"id": "...", "title": "...", "color": "#...", "color_id": "...", "archived_at": "..."}], "count": 1, "max": ...}``
   * - ``/api/sticky-notes/archive/<note_id>``
     - GET
     - פתק אחד מהארכיון, מלא, עם תקצירי השרשורים שלו — כשפותחים כרטיס. פתק שאינו בארכיון או אינו של המשתמש ← ``404 note_not_found``; מזהה פגום ← ``400 invalid_note_id``. כשל בקריאת השרשורים אינו מפיל את התשובה: ``threads_unavailable: true``
     - ✅
     - -
     - ``{"ok": true, "note": {...}}``
   * - ``/api/sticky-notes/note/<note_id>/files-page-pin``
     - POST
     - נעיצת פתק לוח לראש עמוד הקבצים (:ref:`sticky-notes-files-page-pin`). הפתק נשאר בלוח, ו-``updated_at`` אינו משתנה. פתק שאינו של המשתמש ← ``404 note_not_found``; פתק בארכיון ← ``409 note_archived``; פתק שאינו פתק לוח ← ``400 not_a_board_note``; כבר נעוץ ← ``200`` עם ``already_pinned: true``, בלי כתיבה. תקרה מלאה ← ``409 files_page_pins_full`` עם ``max`` (התקרה שחלה), ``pinned`` ו-``device_limited`` (המכשיר הוריד את התקרה), וספירה שנכשלה ← ``409 note_quota_unknown``. אין הסרה אוטומטית של פתק ישן
     - ✅
     - ``{"device_limit": 2}`` — אופציונלי: כמה כרטיסים נכנסים בשורה בעמוד הקבצים במסך שממנו נועצים. רק מוריד את התקרה. שדה שלא נשלח, ``null``, או גוף ריק ← התקרה הכללית; ערך שנשלח חייב להיות ``int`` שאינו ``bool`` ואינו שלילי, ואחרת ``400 invalid_device_limit``. גוף שנשלח ואינו אובייקט — גם JSON פגום או ``null`` — ← ``400 invalid_payload``
     - ``{"ok": true, "already_pinned": false, "files_page_pinned_at": "...", "note": {...}}``
   * - ``/api/sticky-notes/note/<note_id>/files-page-pin``
     - DELETE
     - הסרת הנעיצה מעמוד הקבצים; הפתק נשאר בלוח. פתק שאינו של המשתמש ← ``404 note_not_found``; פתק שאינו נעוץ ← ``200`` עם ``already_unpinned: true``
     - ✅
     - -
     - ``{"ok": true, "already_unpinned": false, "files_page_pinned_at": null}``
   * - ``/api/sticky-notes/files-page``
     - GET
     - כרטיסי ראש עמוד הקבצים — הפתקים הנעוצים, מהראשון שננעץ לאחרון. ``label`` הוא השם, ובלעדיו השורה הראשונה של הפתק (``sticky_notes_target.note_label``). ``max`` היא התקרה הכללית (``sticky_notes_target.MAX_FILES_PAGE_PINNED_NOTES``). ``blocked_on_user`` — "עצר ומחכה לך" לכל כרטיס: ``true`` או ``false``, ו-``null`` בכל הכרטיסים, עם ``threads_unavailable: true``, כשקריאת השרשורים נכשלה (:ref:`sticky-notes-files-page-pin`). שאילתה שנכשלה ← ``500``, ולא רשימה ריקה
     - ✅
     - -
     - ``{"ok": true, "notes": [{"id": "...", "label": "...", "color": "#...", "color_id": "...", "files_page_pinned_at": "...", "blocked_on_user": false}], "count": 1, "max": 5}``
   * - ``/api/sticky-notes/files-page/<note_id>``
     - GET
     - פתק נעוץ אחד, מלא, עם תקצירי השרשורים שלו — כשפותחים כרטיס בעמוד הקבצים. פתק שאינו נעוץ, בארכיון או אינו של המשתמש ← ``404 note_not_found``; מזהה פגום ← ``400 invalid_note_id``. כשל בקריאת השרשורים: ``threads_unavailable: true``
     - ✅
     - -
     - ``{"ok": true, "note": {...}}``
   * - ``/api/sticky-notes/search``
     - GET
     - חיפוש בפתקים של המשתמש, בשם, בגוף ובתגובות שבשרשורים, בכל היעדים (:ref:`sticky-notes-search-regex`). ``q`` חובה: ריק ← ``400 empty_query``, ארוך מהתקרה ← ``400 query_too_long`` עם ``max``, ותו NUL ← ``400 invalid_query``. ``color`` מסנן לפי צבע (מזהה לא מוכר ← ``400 invalid_color`` עם ``allowed``). **פתקי הארכיון מוסתרים**, ו-``include_archived=1`` מוסיף אותם; כל ערך אחר מלבד ``0`` או כלום ← ``400 invalid_include_archived`` עם ``allowed``. ``limit`` לא מספרי או קטן מאחד ← ברירת המחדל, וגדול מהתקרה ← נחתך. כל פגיעה מחזירה תצוגה מקדימה, **ולא את גוף הפתק**, ו-``body_match`` — האם הגוף עצמו תאם. פגיעה שנמצאה בתגובה נושאת ``thread_match`` (מזהה השרשור, ``status``, קטע מהתגובה, והאם הקטע נחתך בתחילתו או בסופו), ו-``url`` שלה נושא ``?thread=`` כדי שהפתק ייפתח עם השרשור פתוח; אחרת ``thread_match: null``. כשל של המסד בחיפוש בתגובות: ``threads_unavailable: true``, והפגיעות לפי השם והגוף בלבד
     - ✅
     - -
     - ``{"ok": true, "query": "...", "color_id": "", "include_archived": false, "count": 1, "truncated": false, "results": [{"id": "...", "url": "/note/...?thread=...", "title": "...", "preview": "...", "preview_truncated": false, "body_match": false, "thread_match": {"thread_id": "...", "status": "open", "snippet": "...", "snippet_cut_start": false, "snippet_cut_end": true}, "color": "#...", "color_id": "...", "updated_at": "...", "target": "board", "board_id": "..."}]}``
   * - ``/api/sticky-notes/note/<note_id>/threads``
     - GET
     - תקצירי שרשורי התגובות של הפתק, בלי התגובות — לבועות. ``comment_count`` הוא מספר התגובות שהמשתמש רואה, בלי "התגובה נמחקה" (``nt.live_comment_count``). ``blocked_on_user`` — השרשור "עצר ומחכה לך" (:ref:`sticky-notes-threads-blocked-server`). ``threads_revision`` — סימן השינוי של השרשורים של הפתק, שרק עולה; גם בכל תשובה שנושאת תקצירים, ובדגימה ``?versions=1`` של רשימות הפתקים (:ref:`סימן השינוי של השרשורים <sticky-notes-threads-signal>`). פתק שאינו של המשתמש ← ``404 note_not_found`` (:ref:`sticky-notes-threads-server`)
     - ✅
     - -
     - ``{"ok": true, "threads": [{"id": "...", "number": 1, "status": "open", "comment_count": 2, "awaits_user": true, "blocked_on_user": false}], "threads_revision": 3}``
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>``
     - GET
     - שרשור אחד עם כל התגובות שלו, ותקצירי כל השרשורים של הפתק. ``edited_at`` — מתי התגובה נערכה (``null`` אם לא); ``deleted: true`` — "התגובה נמחקה", ואז שדות הכותב והגוף ריקים. ``blocks_on_user`` — הסוכן סימן את התגובה "עצר ומחכה לך". ``revision`` — גרסת השרשור, שעולה באחת בכל כתיבה; גם ב-``thread`` של כל תשובת כתיבה, והלקוח משווה ביניהן (:ref:`sticky-notes-threads-comment-actions`)
     - ✅
     - -
     - ``{"ok": true, "thread": {..., "resolved_by_label": "", "resolved_at": null, "revision": 3, "comments": [{"id", "author_kind", "author_label", "author_initials", "author_tone", "working_on", "body", "created_at", "edited_at", "deleted", "blocks_on_user"}]}, "threads": [...], "threads_revision": 3}``
   * - ``/api/sticky-notes/note/<note_id>/threads``
     - POST
     - שרשור חדש עם התגובה הראשונה שלו (``201``)
     - ✅
     - ``{"body": "..."}`` — עד ``MAX_COMMENT_CHARS`` תווים; ריק ← ``400 empty_body``, ארוך ← ``400 body_too_long``
     - ``{"ok": true, "action": "created", "thread_id": "...", "thread": {...}, "comment": {...}, "threads": [...], "threads_revision": 1}`` — נקרא מהמסד אחרי הכתיבה. כל אחד משני השדות יכול להיות ``null`` לבד, כי הם נקראים בנפרד: ``thread`` — כשהקריאה החוזרת של השרשור החדש נכשלה (רק ביצירה; בשאר הכתיבות הוא המסמך שהכתיבה עצמה החזירה), ו-``threads``, ואיתו ``threads_revision`` — כשקריאת התקצירים נכשלה. ``null`` פירושו "לא ידוע, קראו שוב", ולא "ריק"
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>/comments``
     - POST
     - תשובה בשרשור. ``reopen`` (ברירת מחדל ``true``) פותח שרשור שנפתר באותה כתיבה; ``false`` משאיר אותו נפתר
     - ✅
     - ``{"body": "...", "reopen": true}`` — ``reopen`` שאינו בוליאני ← ``400 invalid_reopen``; שרשור מלא ← ``409 thread_full`` / ``409 thread_too_long``
     - כמו ביצירה, עם ``"action": "replied"``
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>/resolve``
     - POST
     - סגירת שרשור, עם משפט סיכום אופציונלי שנשמר כתגובה אחרונה באותה כתיבה
     - ✅
     - ``{}`` או ``{"body": "..."}`` — שרשור שכבר נפתר ← ``409 already_resolved``, ושום דבר לא נכתב
     - כמו ביצירה, עם ``"action": "resolved"``
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>/reopen``
     - POST
     - פתיחה מחדש של שרשור שנפתר, בלי תגובה
     - ✅
     - אין גוף. שרשור פתוח ← ``409 not_resolved``
     - כמו ביצירה, עם ``"action": "reopened"``
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>/comments/<comment_id>``
     - PATCH
     - עריכת תגובה — רק תגובה שהמשתמש כתב. אינה משנה מי כתב אחרון ואינה פותחת שרשור שנפתר (:ref:`sticky-notes-threads-server`)
     - ✅
     - ``{"body": "..."}`` — אותם כללים כמו תגובה חדשה (``400 empty_body`` / ``body_too_long``); תגובה של סוכן ← ``403 comment_not_editable``; תגובה שאינה (או "התגובה נמחקה") ← ``404 comment_not_found``; הגדלה שעוברת את התקרה של השרשור ← ``409 thread_too_long``
     - כמו ביצירה, עם ``"action": "edited"`` (או ``"unchanged"`` כשהטקסט זהה, ואז שום דבר לא נכתב). ``comment`` הוא התגובה שנערכה, כפי שנשמרה
   * - ``/api/sticky-notes/note/<note_id>/threads/<thread_id>/comments/<comment_id>``
     - DELETE
     - מחיקת תגובה — של המשתמש או של סוכן. התגובה היחידה בשרשור מוחלפת ב"התגובה נמחקה" והשרשור נשאר; אחרת היא יורדת
     - ✅
     - אין גוף. תגובה שאינה ← ``404 comment_not_found``
     - כמו ביצירה, עם ``"action": "comment_deleted"``, ``deleted_comment_id`` ו-``removed`` (``true`` — ירדה; ``false`` — הוחלפה, ואז ``comment`` הוא "התגובה נמחקה")
   * - ``/api/shared/save``
     - POST
     - שמירת שיתוף פנימי כקובץ Markdown תחת חשבון המשתמש
     - ✅
     - ``{"share_id": "string", "file_name": "optional override"}``
     - ``{"ok": true, "file_id": "...", "file_name": "...", "version": 1}``
   * - ``/api/code/run/limits``
     - GET
     - מגבלות וזמינות להרצת קוד (Premium/Admin בלבד)
     - ✅
     - -
     - ``{"enabled": true|false, "limits": {...}, "allowed_imports": [...]}``
   * - ``/api/code/run``
     - POST
     - הרצת קוד Python (Premium/Admin בלבד)
     - ✅
     - ``{"code": "...", "timeout": 5, "memory_limit_mb": 128}``
     - ``{"success": true|false, "stdout": "...", "stderr": "...", "exit_code": 0, "execution_time_ms": 12, "truncated": false, "error": null}``
   * - ``/api/stats``
     - GET
     - סטטיסטיקות
     - ✅
     - -
     - JSON

Authentication Flow
-------------------

.. mermaid::

   sequenceDiagram
       participant U as User
       participant W as WebApp
       participant T as Telegram
       U->>W: GET /login?next=/page
       W-->>U: Login page with Telegram Widget
       U->>T: Click "Login"
       T-->>U: Redirect to /auth/telegram?next=/page
       U->>W: GET /auth/telegram (next, user data, hash)
       W->>W: Verify hash with BOT_TOKEN
       W-->>U: Set session cookie, redirect to /page (or /dashboard)

Response Schema Example
-----------------------

.. code-block:: json

   {
     "total_files": 156,
     "languages": {
       "python": 45,
       "javascript": 32,
       "java": 20
     },
     "recent_files": [
       {
         "id": "507f1f77bcf86cd799439011",
         "file_name": "example.py",
         "language": "python",
         "created_at": "2025-10-10T10:30:00Z"
       }
     ]
   }

Errors
------

.. code-block:: json

   {"error": "Authentication required", "redirect": "/login"}

.. code-block:: json

   {"error": "File not found", "file_id": "507f1f77bcf86cd799439011"}

שגיאות נפוצות – ``POST /api/shared/save``
-----------------------------------------

.. code-block:: json

   {"error": "Missing share_id"}

.. code-block:: json

   {"error": "Share not found", "share_id": "abcd1234"}

.. code-block:: json

   {"error": "Invalid file name"}

קישורים
-------

- :doc:`overview`
- :doc:`/architecture`

מסנן ושדות קלט ל-``/files``
----------------------------

טבלת פרמטרים
^^^^^^^^^^^^^

.. list-table:: ``/files`` parameters
   :header-rows: 1

   * - פרמטר
     - סוג
     - ברירת מחדל
     - תיאור
   * - ``q``
     - string
     - -
     - מחרוזת חיפוש (טקסט חופשי)
   * - ``lang``
     - string
     - -
     - סינון לפי שפת תכנות (``python``, ``js`` וכו')
   * - ``category``
     - string
     - -
     - קטגוריית קובץ/תיוג לוגי
   * - ``sort``
     - string
     - ``created_at_desc``
     - סדר מיון (``created_at_desc``/``created_at_asc``)
   * - ``cursor``
     - string
     - -
     - קורסור לדפדוף מבוסס זמן+``_id`` (ראו :doc:`/database/cursor-pagination`)
   * - ``repo``
     - string
     - -
     - סינון לפי ריפו/מקור אם רלוונטי

דוגמאות בקשה
^^^^^^^^^^^^^

.. code-block:: sh

   # חיפוש בסיסי
   curl -isS "https://<host>/files?q=pagination&lang=python"

   # דף שני עם קורסור
   curl -isS "https://<host>/files?cursor=<TOKEN>"

דוגמאות תגובה
^^^^^^^^^^^^^^

.. code-block:: html

   <!-- HTML מקוצר לצורך דוגמה -->
   <div class="files-list">
     <div class="file">
       <a href="/file/507f1f77bcf86cd799439011">example.py</a>
       <span class="lang">python</span>
       <time datetime="2025-10-10T10:30:00Z">2025-10-10</time>
     </div>
   </div>
