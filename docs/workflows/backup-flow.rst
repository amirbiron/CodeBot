:summary: זרימת הגיבוי והשחזור מקצה לקצה: סוגי הגיבויים, יצירת גיבוי מלא, שחזור, העלאה ל-Google Drive והניקוי של גיבויים ישנים שם, ניהול הגיבויים הקיימים, וייבוא ZIP חיצוני.

זרימת גיבוי ושחזור (Backup Flow)
===================================

סקירה כללית
------------

מערכת הגיבויים מאפשרת:
- יצירת גיבוי מלא של כל קבצי המשתמש
- שחזור מגיבוי
- ניהול גיבויים (הורדה, מחיקה, דירוג)
- גיבויים אוטומטיים ל-Google Drive

סוגי גיבויים
-------------

.. list-table:: סוגי גיבויים
   :header-rows: 1
   :widths: 20 30 50

   * - סוג
     - מזהה
     - תיאור
   * - Full Backup
     - ``full_backup``
     - גיבוי מלא של כל הקבצים
   * - GitHub Repo Backup
     - ``github_repo_zip``
     - גיבוי של repository מ-GitHub

העלאה ל-Google Drive אינה גיבוי שנשמר ברשימת הגיבויים של הבוט, ולכן אינה בטבלה. ה-ZIP שנבנה לה ב-``create_full_backup_zip_bytes`` נושא ``metadata.json`` עם ``backup_type`` בצורה ``drive_manual_<קטגוריה>`` — ראו :ref:`backup-flow-drive`.

מבנה ה-ZIP של גיבוי ריפו
~~~~~~~~~~~~~~~~~~~~~~~~~

‏``github_repo_zip`` אינו ארכיון שהבוט בונה בעצמו. הוא ה-zipball הרשמי של GitHub — שכל תוכנו יושב תחת תיקייה אחת בשם ``owner-repo-sha`` — ואליו מתווסף ``metadata.json`` **בשורש הארכיון**::

   metadata.json
   owner-repo-6dfaac9/README.md
   owner-repo-6dfaac9/src/main.py

**השחזור לריפו סופר תיקיות בלבד.** קובץ בשורש אינו מכיל ``/``, ולכן אינו משתתף בספירה: נשארת תיקייה אחת, היא נחתכת, והתוכן נוחת בשורש הריפו. ``metadata.json`` עולה לריפו יחד עם התוכן — כך זה תמיד היה, וקובץ בשם הזה בשורש אינו מפריע.

**והמחיר של הכלל הזה, שהוא מכוון:** ZIP שאינו גיבוי — למשל ``README.md`` בשורש לצד ``src/`` — יאבד רובד, ו-``src/main.py`` ייכתב כ-``main.py``. המסך שמבקש את הקובץ מתריע על כך לפני ההעלאה, ב-``RESTORE_ZIP_PROMPT`` שב-``github_menu_handler.py``.

.. warning::

   ‏``detect_zip_common_root`` **אינה מתאימה למסלול הזה**, ואין לאחד ביניהם. היא מבטלת את זיהוי השורש ברגע שיש קובץ בשורש — כלל נכון לייבוא ZIP, שמונע חיתוך שגוי של ארכיון כמו ``README.md`` לצד ``src/`` — אבל כאן ``metadata.json`` מפעיל אותו, והריפו כולו נפרס בתוך תיקייה בשם ``owner-repo-sha``. האיחוד הזה כבר נעשה פעם אחת ושבר את השחזור.

יצירת גיבוי מלא
----------------

.. mermaid::

   sequenceDiagram
       participant U as User
       participant B as Bot
       participant H as Backup Handler
       participant BS as BackupService
       participant DB as MongoDB
       participant ZIP as ZIP Creator

       U->>B: 📦 גיבוי ושחזור → יצירת גיבוי
       B->>H: handle_create_backup()
       H->>DB: שליפת כל הקבצים של המשתמש
       DB-->>H: files[]
       
       H->>BS: create_backup(user_id, files)
       BS->>ZIP: יצירת ZIP
       loop לכל קובץ
         ZIP->>ZIP: הוספת קובץ ל-ZIP
         ZIP->>ZIP: הוספת metadata
       end
       
       ZIP->>ZIP: הוספת metadata.json
       ZIP-->>BS: zip_bytes
       BS->>DB: שמירת metadata גיבוי
       DB-->>BS: backup_id
       BS-->>H: backup_info
       H->>U: הורדת קובץ ZIP

**מבנה metadata.json:**

.. code-block:: json

   {
     "version": "1.0",
     "created_at": "2025-01-15T10:30:00Z",
     "user_id": 123456789,
     "total_files": 150,
     "total_size": 5242880,
     "files": [
       {
         "file_name": "example.py",
         "programming_language": "python",
         "code": "...",
         "note": "Example file",
         "tags": ["example"],
         "version": 3,
         "created_at": "2025-01-10T08:00:00Z",
         "updated_at": "2025-01-12T14:30:00Z"
       }
     ]
   }

שחזור מגיבוי
--------------

.. mermaid::

   sequenceDiagram
       participant U as User
       participant B as Bot
       participant H as Backup Handler
       participant BS as BackupService
       participant ZIP as ZIP Extractor
       participant DB as MongoDB

       U->>B: 📦 גיבוי ושחזור → שחזור מגיבוי
       B->>H: handle_restore_backup()
       H->>U: רשימת גיבויים זמינים
       U->>H: בחירת גיבוי
       
       H->>BS: get_backup(backup_id)
       BS->>DB: שליפת metadata
       DB-->>BS: backup_metadata
       BS->>ZIP: פתיחת ZIP
       ZIP->>ZIP: קריאת metadata.json
       ZIP->>ZIP: חילוץ קבצים
       ZIP-->>BS: files[]
       
       BS->>BS: בדיקת כפילויות
       loop לכל קובץ
         alt קובץ קיים
           BS->>U: "החלף {filename}? (כן/לא/דלג)"
           U->>BS: החלטה
         end
         BS->>DB: שמירת קובץ
       end
       
       BS-->>H: restore_result
       H->>U: "שוחזרו {count} קבצים"

.. _backup-flow-personal-restore:

שחזור הגיבוי האישי בוובאפ
~~~~~~~~~~~~~~~~~~~~~~~~~

הכפתור "שחזר מקובץ ZIP" בעמוד ההגדרות משחזר את הגיבוי האישי (``PersonalBackupService.restore_user_data``): קבצים וקבצים גדולים, אוספים, סימניות, לוחות, פתקים ושרשורי התגובות שלהם, וההעדפות.

- **קבצים.** ``save_code_snippet`` ו-``save_large_file`` מחזירות ``False`` בכשל ולא זורקות, והשחזור בודק את הערך: קובץ שלא נשמר אינו נספר, ונכנס לסיכום. עד דצמבר 2026 הוא נספר כמשוחזר.
- **אוספים.** אוסף שנוצר מקבל מהגיבוי את הסדר, את מצב הארכיון ואת התיקיות; פריט — את התיקייה, התגיות, הנעיצה והסדר, ואת מצב העבודה רק בשולחן העבודה (``WORKSPACE_COLLECTION_NAME``), שם בלבד יש לו משמעות. אוסף שכבר בחשבון — לפי המזהה שלו (שחזור לאותו חשבון, גם אחרי שינוי שם), ואחרת לפי השם, רק כשיש בחשבון אוסף אחד בשם הזה ואוסף אחר מהגיבוי עוד לא מופה אליו — אינו משתנה, והפריטים מהגיבוי נוספים אליו: לתיקייה רק כשהיא כבר קיימת בו, ואחרת לשורש. שם של אוסף אינו ייחודי, ולכן כשיש כמה אוספים בשם הזה, או שאוסף אחר מהגיבוי כבר מופה לאוסף בשם הזה, האוסף משוחזר כאוסף נפרד ונכנס לסיכום (הכרעת המשתמש, דצמבר 2026). עד דצמבר 2026 ההתאמה הייתה לפי שם בלבד, ואוספים שונים באותו שם התמזגו לאחד. כשאי אפשר לקרוא את האוספים שבחשבון, כל אוסף מהגיבוי נוצר מחדש — עדיף כפילות מאוספים שלא שוחזרו — ושורה בסיכום אומרת שייתכן שחלקם כפולים. תגיות פסולות מהגיבוי אינן נשלחות ל-``add_items``, במקום שכל הפריטים של האוסף ייכשלו יחד, ובלי השדה ``add_items`` אינו נוגע בתגיות: פריט חדש נוסף בלי תגיות, ופריט שכבר היה באוסף שומר את התגיות שלו — והסיכום אומר את שניהם, כי השחזור אינו יודע מראש איזה מהם; פריט שהכתיבה שלו נכשלה בתוך ``add_items`` נספר ב-``failed`` של התשובה ונכנס לסיכום. ``rules`` אינו משוחזר (הכרעת המשתמש, דצמבר 2026): בממשק אין דרך ליצור אוסף חכם. ה-API (``POST`` ב-``webapp/collections_api.py``) כן מקבל ``mode`` ו-``rules``, ולכן אוסף חכם שנוצר דרכו חוזר עם ה-``mode`` שלו ובלי הכללים.
- **פתקים ושרשורים** — :ref:`sticky-notes-backup-restore`.
- **מזהים בגיבוי הם קלט חיצוני.** מזהה של אוסף שאינו מחרוזת אינו ממופה, ופריט שההפניה שלו לאוסף אינה מחרוזת נספר כרשומה פגומה (``_backup_ref``); רשימת אוספים או פריטים שאינה רשימה נכנסת לסיכום בשורה אחת (``_backup_list``). עד דצמבר 2026 מזהה כזה, למשל רשימה מגיבוי שנערך ביד, זרק ``TypeError`` מחוץ ל-``try`` של כל רשומה, והשחזור נעצר לפני הסימניות, הלוחות והפתקים.
- **שחזור אחד לכל משתמש בו-זמנית.** שני הראוטים — ``POST /api/backup/restore-async``, שהכפתור קורא לו, ו-``POST /api/backup/restore`` הסינכרוני — תובעים קודם job ב-``restore_jobs`` (``_claim_restore`` ב-``webapp/backup_api.py``). האינדקס הייחודי ``restore_jobs_one_running_per_user`` מתיר job אחד ב-``status: running`` למשתמש, ושחזור שני מקבל ``409``. התביעה משתחררת בסוף השחזור (``_finish_restore_job``), או ב-TTL של ``restore_jobs`` כשהתהליך מת באמצע — שעה אחרי התחילה, ולכן שחזור שרץ יותר משעה מאבד את התביעה. זה מה שהופך את בדיקות "כבר קיים" של השירות — קריאה ואז כתיבה — לנכונות. עד דצמבר 2026 רק הראוט האסינכרוני תבע.

  - **בלי האינדקסים אין שחזור** (הכרעת המשתמש, דצמבר 2026). התביעה בודקת קודם שהאינדקסים קיימים במסד, בקריאה חוזרת ולא לפי ערך ההחזרה של ``create_index`` (``_ensure_restore_indexes``), ויוצרת אותם כשהם חסרים — כך מסד שלא היה זמין בעליית הוובאפ אינו משאיר את התהליך בלי ההגנה עד הפריסה הבאה. כשאי אפשר, כשאין מסד אמיתי (מצב NoOp, ``has_real_database`` — שם ``insert_one`` "מצליח" בלי לכתוב, ולכן זה נבדק בכל תביעה), או כשהתביעה עצמה נכשלת במסד, התשובה היא ``503`` עם JSON ("השחזור לא זמין כרגע"), והשחזור הבא מנסה שוב. עד דצמבר 2026 כשל כזה עלה מחוץ ל-``try`` של הראוט, והוובאפ החזיר דף HTML שהממשק אינו יודע לקרוא.
  - **סוף השחזור משחרר את התביעה גם כשהסיכום לא נכנס.** כשכתיבת הסיכום ל-job נכשלת — סיכום שעובר את תקרת המסמך במונגו (``DocumentTooLarge``, שיורש מ-``bson.errors.InvalidDocument`` ולא מ-``PyMongoError``), או הודעה עם surrogate בודד, ש-``json.loads`` מייצר מגיבוי ערוך ו-bson זורק עליו ``UnicodeEncodeError`` — נכתב עדכון קטן: אותו סטטוס, המונים, ובמקום רשימת ההודעות שורה אחת שאומרת שהסיכום המלא לא נשמר וכמה הודעות היו בו. נכשל גם הוא — הכשל בלוג, והתביעה משתחררת ב-TTL.

- **תקרת הקובץ ותקרת הבקשה.** שני הראוטים קוראים את הקובץ ב-``_uploaded_restore_zip``: הקובץ עד ``MAX_UPLOAD_SIZE`` — אותו מספר שהשירות מקבל והייצוא בודק (``MAX_RESTORE_ZIP_SIZE``) — וגוף הבקשה עד ``_RESTORE_BODY_CAP``, כלומר הקובץ ועוד מרווח למעטפת ה-multipart (``_MULTIPART_ENVELOPE_MARGIN``, ושם גם המדידה שהמספר נגזר ממנה). עד דצמבר 2026 גוף הבקשה נבדק מול תקרת הקובץ עצמה, ולכן ZIP קרוב לתקרה, שהייצוא אישר, נדחה בהעלאה.
- **העדפות הגיבוי ל-Drive.** משוחזרות רק שתי הבחירות של המשתמש: התדירות והמינימום לשמירה (``_restore_drive_prefs``). התדירות נכתבת כמו בחירה במסך (``write_drive_schedule``): רק לחשבון שמחובר ל-Drive, ועם מועד חדש. בחשבון שלא מחובר היא נכנסת לסיכום. "כבוי" לא משוחזר, כי גם ניתוק כותב אותו, ושחזור שלו היה מכבה בשקט גיבוי שפועל בחשבון. זמני הגיבויים, המועד הבא והתיקייה שייכים לחשבון שממנו יצא הגיבוי, ולכן לא חוזרים. עד דצמבר 2026 ההעדפות נכתבו כמו שהן: חשבון לא מחובר קיבל תדירות פעילה, והגיבוי שלו נכשל ונוסה שוב.
- **גיבוי שלא הצלחנו לקרוא את כולו אינו נוצר.** כל כשל קריאה — אוספים, סימניות, לוחות, פתקים, העדפות — עולה מ-``export_user_data``: כחריגה של המסד, או כ-``BackupReadFailed`` כשהמקור מחזיר כשל ולא זורק. זה חל על שלושת הקוראים: ההורדה מההגדרות, הגיבוי לדיסק והגיבוי ל-Drive. אוסף שנמחק באמצע הייצוא אינו כשל, והוא מזוהה לפי הקוד ``COLLECTION_NOT_FOUND`` ולא לפי הטקסט של השגיאה. כשהקריאה המאוחדת של הסימניות נכשלת, הייצוא עובר לקריאה המקובצת ורושם שורת לוג, כי בה חלק מפרטי העוגן חסרים. עד דצמבר 2026 חלקים שלא נקראו יצאו ריקים והגיבוי דווח כהצלחה, והניקוי היה מוחק בהדרגה את השלמים ומשאיר את החסרים.
- **גיבוי שהשחזור לא יקבל אינו נוצר.** הייצוא (``export_user_data``) בודק בסוף את אותן שלוש תקרות שהשחזור בודק — לכל קובץ בארכיון, לסך ול-ZIP — ונכשל ב-``BackupNotRestorable``; ההורדה מחזירה שגיאה, והגיבוי המתוזמן נרשם כנכשל. עד דצמבר 2026 גיבוי כזה דווח כהצלחה, והשחזור דחה אותו כולו.
- **הסיכום.** כל מה שלא חזר כמו שהיה נכנס ל-``errors`` של ``restore_user_data`` עם הסיבה — אוסף שנדחה (למשל בתקרת האוספים), פריטים או תיקייה שלא נוספו, פתק שחזר בלי השם או שהקובץ שלו לא נמצא. הסיכום בהגדרות מציג אותם ברשימה שנפתחת במקום, "N הודעות על השחזור" (``buildRestoreMessages`` ב-``webapp/templates/settings.html``), והטקסט נכנס ב-``textContent``. עד דצמבר 2026 הוצג רק מספר, עם הפניה ל-console שאין בטאבלט.

.. _backup-flow-drive:

גיבוי ל-Google Drive
---------------------

לבוט ולוובאפ יש חיבור Drive נפרד, ולכל אחד תזמון ומתזמן משלו — ראו :ref:`drive-owner`. הפונקציות שמוזכרות כאן מתועדות ב-:doc:`/services/google_drive_service`.

**בבוט** (``handlers/drive/menu.py``, עם ``drive_owner.BOT``):

- **התחברות** — ב-Device Flow: ``start_device_authorization`` מחזיר קוד שהמשתמש מקליד בדף של גוגל, והבוט בודק אם האישור הגיע (``poll_device_token``) בשלוש דרכים: בדיקה ברקע, הכפתור ``drive_poll_once``, והודעה שהמשתמש שולח בצ'אט בזמן ההמתנה (``handle_text``). בשלושתן החיבור מוצג כ"הושלם" רק אחרי שהטוקנים נשמרו (``_save_auth_tokens``).
- **גיבוי ידני** — בחירת קטגוריה ואישור (``drive_simple_confirm``). בקטגוריה ``zip`` עולים קבצי ה-ZIP השמורים בבוט שעוד לא הועלו (``upload_all_saved_zip_backups``); בקטגוריה ``all`` נבנה ZIP מלא (``create_full_backup_zip_bytes``) ועולה (``upload_bytes``) לתת-התיקייה של הקטגוריה (``compute_subpath``), בשם מ-``compute_friendly_name``.
- **תזמון** — ``drive_set_schedule:<key>`` שומר בהעדפות של הבוט את התזמון (``schedule``) ואת הקטגוריה (``schedule_category``), ויוצר job ב-job queue של הבוט (``_ensure_schedule_job``). כל הרצה קוראת ל-``perform_scheduled_backup``, שמעלה לפי הקטגוריה: ``zip``, ‏``by_repo`` (ZIP לכל ריפו, ``create_repo_grouped_zip_bytes``), או ZIP אחד ל-``all`` / ``large`` / ``other``. אחרי עלייה מחדש ה-job ``drive_reschedule`` ב-``main.py`` משחזר את ה-jobs של מי שיש לו תזמון פעיל (``get_users_with_active_drive_schedule``).

**בוובאפ** (עם ``drive_owner.WEBAPP``):

- **התחברות** — בהפניה לגוגל (``webapp/drive_auth.py``), ראו :ref:`drive-webapp-connect`.
- **מה עולה** — הגיבוי האישי המלא (``PersonalBackupService.export_user_data``), כ-ZIP אחד לתיקיית היעד של הוובאפ (``upload_bytes_outcome`` בלי תת-תיקייה), ב-``_perform_drive_backup`` שב-``webapp/backup_scheduler.py``. מכל קובץ נשמרת הגרסה שרשימת הקבצים בוובאפ מציגה: אותו כלל, ``LATEST_VERSION_SORT_BY`` שב-``file_versions.py``. הקבצים נקראים מהמסד ונכתבים ל-ZIP אחד-אחד (``iter_latest_active_snippets`` ו-``iter_latest_active_large_files`` ב-``Repository``), בלי מיון במסד ובלי תקרת כמות. כשל בקריאה של כל חלק מכשיל את כל הגיבוי, וגיבוי חלקי לא עולה כהצלחה (:ref:`backup-flow-personal-restore`) — וגם כשאין מסד אמיתי (מצב NoOp), במקום ZIP ריק.
- **"גבה עכשיו"** — ``POST /api/drive/backup-now`` מסמן ``manual_backup_status`` כ-``running``, רק במסמך של משתמש מחובר, ומריץ את הגיבוי ברקע. הדף קורא את המצב מ-``GET /api/drive/backup-status``.
- **תזמון** — ``POST /api/drive/schedule`` שומר ``schedule_key`` ו-``schedule_next_at``. ה-thread של ``webapp/backup_scheduler.py`` סורק כל ``SCAN_INTERVAL_SECONDS``, תופס אטומית משתמש שהגיע זמנו (``_drive_claim_filter``, עם אינדקס משלו) ומריץ את הגיבוי.
- **הניסיון האחרון** — כל גיבוי, מתוזמן או "גבה עכשיו", רושם בהעדפות מתי נגמר ולמה נכשל (``_record_drive_attempt``, ``None`` בהצלחה). משם "גיבוי אחרון" בכרטיס בהגדרות יודע גם על גיבוי לילי שנכשל. Drive מלא מקבל סיבה משלו, ``FAILURE_STORAGE_FULL``.

.. _backup-flow-drive-cleanup:

ניקוי גיבויים ישנים ב-Drive (וובאפ)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

אחרי כל גיבוי של הוובאפ שעלה, גיבויים ישנים עוברים לפח של Drive (``_cleanup_drive_backups``). מהפח אפשר לשחזר עד 30 יום.

**מה עובר לפח.** גיבוי שמתקיימים בו שני התנאים יחד: הוא לא בין N החדשים, וגם עברו עליו ``DRIVE_BACKUP_RETENTION_DAYS`` ימים. N הוא לכן **מינימום** ולא מקסימום: בגיבוי יומי כל הימים האחרונים נשארים גם כש-N קטן מהם, כדי שגרסה מלפני תקלה שהתגלתה מאוחר עדיין תהיה בתיקייה. ההחלטה יושבת במודול טהור, ``services/backup_retention.py``, וגם הניקוי של הגיבוי לדיסק עובר דרכו.

**N הוא הבחירה של המשתמש**, "לשמור לפחות" בכרטיס (``POST /api/drive/keep``, בטווח ``KEEP_MIN`` עד ``KEEP_MAX``). ברירת המחדל היא ``DRIVE_BACKUP_MAX_PER_USER``. הערך נבדק בכל קריאה ולא רק בשמירה (``stored_keep``), כי ההעדפות מגיעות גם מגיבוי ששוחזר, והמספר הזה קובע מה עובר לפח. שינוי המספר לא מעביר כלום באותו רגע, אלא רק אחרי הגיבוי המוצלח הבא.

- **בלי תמונה מלאה לא נוגעים בכלום.** כשאי אפשר לקרוא את ההעדפות, או כשהרשימה מ-Drive לא הושלמה, אין ניקוי בסבב הזה, והגיבוי הבא מנסה שוב.
- **הניקוי לא משנה את תוצאת הגיבוי.** כשל בו נשלח כ-``webapp_drive_cleanup_failed`` (:ref:`drive-events`) ולא עולה, כי גיבוי שנרשם ככשל היה עולה שוב בניסיון החוזר.
- **הקובץ שעלה עכשיו נספר תמיד**, גם אם הרשימה של Drive עוד לא מכירה אותו.
- **הגיל נבדק נכון למועד שתוכנן** ולא לרגע שבו הניקוי רץ. זה אותו מועד שהכרטיס חישב לפיו, ולכן מה שהוצג שם הוא מה שעובר.
- **מה לא מנוקה:** קובץ בלי הסימון של הוובאפ ושל המשתמש, גיבוי שהמשתמש העביר לתיקייה אחרת, וגיבויים מלפני דצמבר 2026, שנמצאים בתיקייה הישנה (:ref:`drive-owner`).

איך הגיבויים מזוהים, ואיך קוראים את הרשימה ומעבירים לפח: :ref:`drive-backup-files`.

.. _backup-flow-drive-card:

הכרטיס בהגדרות
~~~~~~~~~~~~~~~

הכרטיס "גיבוי אוטומטי ל-Drive" יושב בקבצים משלו: ``webapp/templates/components/drive_backup_card.html``, ‏``webapp/static/css/drive-backup-card.css``, ‏``webapp/static/js/drive-backup-card.js``, והנתונים מ-``webapp/drive_backup_card.py``.

- **שתי קריאות.** ``GET /api/drive/status`` ממלאת את הכרטיס מההעדפות השמורות ולא פונה לגוגל. ``GET /api/drive/backups`` מחכה לגוגל, ונשלחת אחרי שהכרטיס כבר מוצג. כשגוגל איטי או לא עונה, רק הרשימה מציגה הודעה. הקריאה השנייה לא יוצרת תיקייה: לפני הגיבוי הראשון הרשימה ריקה, ושם התיקייה מוצג בלי קישור.
- **"הבא בתור"** — ``schedule_next_at`` מחזיק מועד רגיל, ניסיון חוזר, או ערך זמני בזמן שגיבוי רץ. ``drive_schedule_state`` אומרת איזה מהם (``NEXT_*``), וה-JavaScript לא מנחש. הערך הזמני מזוהה לפי ``schedule_claim``, שנכתב יחד איתו בתפיסה.
- **"בגיבוי הבא יעברו לפח של Drive"** — השרת מחשב עם אותה מדיניות, על הרשימה כפי שתהיה אחרי הגיבוי הבא. לכל שורה מגיע ``trash_below``: הגיבוי יעבור לפח אם "לשמור לפחות" קטן מהמספר הזה, ו-``null`` אומר שהוא לא עובר בשום בחירה. כך הבורר מעדכן את הרשימה מיד, בלי עותק של המדיניות בדפדפן.
- **חיבור שנדחה** — כשהרשימה מגלה שגוגל דחה את החיבור, זה נרשם כמו בגיבוי (``record_drive_auth_required``), והכרטיס מבקש להתחבר מחדש.

``tests/test_webapp_drive_cleanup.py`` בודק שמה שהכרטיס מבטיח הוא מה שהניקוי מעביר, ו-``tests/test_drive_backup_card_browser.py`` בודק את הכרטיס בדפדפן. טסטים של דפדפן לא רצים ב-CI (:doc:`/testing`).

גיבוי ידני של "הכל" בבוט:

.. mermaid::

   sequenceDiagram
       participant U as משתמש
       participant M as GoogleDriveMenuHandler
       participant GDS as google_drive_service
       participant GD as Google Drive API

       U->>M: drive_sel_all, ואז drive_simple_confirm
       M->>GDS: get_drive_service(owner=BOT)
       M->>GDS: create_full_backup_zip_bytes(user_id, "all")
       M->>GDS: upload_bytes(..., sub_path=compute_subpath("all"), owner=BOT)
       GDS->>GD: files().create() ו-next_chunk()
       GD-->>GDS: file id
       GDS-->>M: file id, או None בכשל
       M->>U: הודעת הצלחה, או הודעת כשל

ניהול גיבויים
--------------

**רשימת גיבויים:**

.. code-block:: python

   backups = await db.get_user_backups(user_id, limit=10, offset=0)
   
   # כל גיבוי כולל:
   {
       'backup_id': ObjectId(...),
       'user_id': 123456789,
       'backup_type': 'full_backup',
       'created_at': datetime(...),
       'file_count': 150,
       'total_size': 5242880,
       'version': '1.0',
       'rating': '🏆 מצוין',  # אופציונלי
       'note': 'גיבוי לפני שינוי גדול',  # אופציונלי
       'repo': 'owner/repo'  # רק ל-github_repo_zip
   }

**פעולות:**

- **הורדה:** ``handle_download_backup(backup_id)``
- **מחיקה:** ``handle_delete_backup(backup_id)``
- **דירוג:** ``handle_rate_backup(backup_id, rating)``
- **הוספת הערה:** ``handle_add_backup_note(backup_id, note)``

**מחיקה מרובה:**

.. code-block:: python

   # בחירת מספר גיבויים
   selected_backups = [backup_id1, backup_id2, ...]
   
   # אישור מחיקה
   await db.delete_backups(selected_backups)
   
   # לוג event
   emit_event("backups_deleted", 
              severity="info",
              user_id=user_id,
              count=len(selected_backups))

ייבוא ZIP חיצוני
-----------------

.. code-block:: python

   async def handle_import_zip(update, context):
       # קבלת קובץ ZIP
       zip_file = await context.bot.get_file(update.message.document.file_id)
       
       # פתיחת ZIP
       with zipfile.ZipFile(zip_file, 'r') as zip_ref:
           # קריאת metadata
           metadata = json.loads(zip_ref.read('metadata.json'))
           
           # זיהוי repository (אם קיים)
           repo = metadata.get('repo') or _detect_repo_from_structure(zip_ref)
           
           # חילוץ קבצים
           for file_info in zip_ref.infolist():
               if file_info.filename.endswith('.py'):
                   code = zip_ref.read(file_info.filename).decode('utf-8')
                   await db.save_file(
                       user_id=user_id,
                       file_name=file_info.filename,
                       code=code,
                       tags=[repo] if repo else []
                   )

Edge Cases
----------

**גיבוי ריק (אין קבצים):**
- נוצר ZIP עם metadata.json בלבד
- המשתמש מקבל הודעה

**שגיאת יצירת ZIP:**
- המשתמש מקבל הודעת שגיאה
- האירוע נרשם ב-Observability

**גיבוי גדול מאוד (>100MB):**
- מוצע להשתמש ב-Google Drive
- או חלוקה למספר גיבויים

**שחזור עם כפילויות:**
- המשתמש מקבל תפריט לכל קובץ
- יכול לבחור: החלף/דלג/שנה שם

**שגיאת Google Drive:**
- אין שמירה מקומית כגיבוי חלופי. בקטגוריות שבונות את ה-ZIP בזיכרון (``all``, ‏``by_repo``, ‏``large``, ‏``other``, וגם הגיבוי של הוובאפ) מה שלא עלה לא נשמר במקום אחר. בקטגוריה ``zip`` (קבצי גיבוי) מועלים ZIPים שכבר שמורים בבוט (``backup_manager``), והם נשארים במקומם. ב-``uploaded_backup_ids`` נרשם ZIP שעלה, וגם ZIP שלא הועלה כי קובץ עם אותו תוכן (לפי md5) כבר נמצא בתיקיית ה-``zip`` ב-Drive (``_upload_all_saved_zip_backups_detailed``). ZIP שההעלאה שלו נכשלה לא נרשם, ולכן בפעם הבאה שהקטגוריה מועלית — ידנית או בתזמון — הוא מועלה שוב, אלא אם נמצא בתיקייה קובץ עם אותו תוכן.
- בבוט, בגיבוי ידני: המשתמש מקבל הודעת כשל, ואין ניסיון חוזר.
- בבוט, בגיבוי מתוזמן: נשלח ``drive_scheduled_backup_result`` עם ``ok`` שקר. כשאי אפשר לבנות שירות Drive מהטוקנים השמורים, המשתמש מקבל בקשה להתחבר מחדש (``drive_scheduled_backup_auth_required``). ההרצה הבאה היא במועד הבא של התזמון.
- בוובאפ: החיבור נבדק מול גוגל לפני שה-ZIP נבנה (:ref:`drive-check-connection`), וכל כשל נשלח כ-``webapp_drive_backup_failed`` עם הסיבה. כשגוגל דחה את החיבור (``auth_required``), מסך ההגדרות מבקש להתחבר מחדש, "גבה עכשיו" אומר זאת, וגיבוי מתוזמן מושהה עד החיבור מחדש — במקום לבנות ZIP ולנסות שוב בכל סריקה. בכל כשל אחר, ב"גבה עכשיו" המצב הופך ל-``error``, וגיבוי מתוזמן מנוסה שוב אחרי המתנה שגדלה בכל ניסיון (``_retry_delay_seconds``). אחרי ``RETRY_MAX_ATTEMPTS`` ניסיונות הוא עובר למועד הרגיל הבא של התזמון, ונשלח ``webapp_backup_retries_exhausted``. כך גם בגיבוי לדיסק. בסוף כל גיבוי מתוזמן המועד הבא נכתב רק אם המשתמש לא שינה את התזמון בזמן שהגיבוי רץ (``_finish_claim``).
- העלאה שנכשלה נרשמת בלוג בשורת ``drive_call_failed`` (``_log_drive_call_failed`` ב-``services/google_drive_service.py``), עם הפעולה שנכשלה וסטטוס ה-HTTP.

**גיבוי פגום:**
- בדיקת תקינות ZIP לפני שחזור
- אם פגום, המשתמש מקבל הודעת שגיאה

קישורים
--------

- :doc:`/api/services.backup_service`
- :doc:`/api/backup_menu_handler`
- :doc:`/services/google_drive_service`
- :doc:`/runbooks/github_backup_restore`
