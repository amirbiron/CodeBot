:summary: הקטלוג הקנוני של שמות האירועים — GitHub, שיתוף ווב, התראות, Google Drive, פתקים דביקים, Repo Analyzer ואירועי ביזנס — עם הכלל לשמות ב-snake_case ובלי PII.

קטלוג אירועים קנוניים
======================

.. admonition:: עיקרון
   :class: tip

   שמרו על שמות אירועים ב-``snake_case``; הימנעו מ-PII. השתמשו ב-``resource`` ו-``attributes``.

GitHub
------

- ``github_rate_limit_check`` — בדיקת Rate Limit.
- ``github_upload_start`` — התחלת תהליך העלאה.
- ``github_upload_saved_error`` — שגיאה בשמירת קובץ שהועלה.
- ``github_upload_direct_error`` — שגיאה בהעלאה ישירה.
- ``github_import_repo_error`` — שגיאה בייבוא ריפו.
- ``github_sync`` — סנכרון קבצים מוצלח.

.. code-block:: json

   {"event":"github_upload_saved_error","severity":"error","request_id":"a3f2c891","repo":"owner/repo","error":"Rate limit exceeded"}

DB
--

- ``db_get_latest_version_error`` — שגיאה בשליפת גרסה אחרונה.
- ``db_save_code_snippet_error`` — שגיאה בשמירת קטע קוד.
- ``db_delete_file_error`` — שגיאה במחיקה.
- ``db_mcp_uploads_index_missing`` — אינדקס של התנהגות על ``mcp_uploads`` — ה-TTL על ``expires_at`` או הייחודי על ``upload_id``, לפי ``index_name`` — אינו במצב המבוקש. בלי ה-TTL העלאות שלא נצרכו אינן נמחקות לעולם, ולכן שער המוכנות של שירות ה-MCP עונה ``503 upload_storage_unavailable`` על כל העלאה עד שהוא מאומת. נשלח מ-``DatabaseManager._create_mcp_uploads_indexes`` בכל עלייה ובכל ניסיון בנייה של השער; הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. ראו :ref:`mcp-uploads`.
- ``db_editor_ai_index_missing`` — אינדקס ה-TTL של המכסות היומיות של כלי ה-AI בעורך הציבורי אינו במצב המבוקש, באוסף שב-``collection`` (``editor_ai_daily_usage``), לפי ``index_name``. בלי ה-TTL המונים של כתובות (כ-HMAC) לא נמחקים אחרי יומיים, בניגוד למה שמדיניות הפרטיות אומרת; הספירה עצמה לא נפגעת. נשלח מ-``DatabaseManager._create_editor_ai_indexes`` בכל עלייה; הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. ראו :ref:`webapp-markdown-editor-ai-quota`.
- ``db_advisor_index_missing`` — אינדקס TTL של מצב היועץ אינו במצב המבוקש באוסף שב-``collection`` (``advisor_history`` או ``advisor_daily_usage``), לפי ``index_name``. בלי ה-TTL של ``advisor_history`` זיכרון השיחה לא נמחק, בניגוד למה שהפתיחה של היועץ מבטיחה לגולש. נשלח מ-``DatabaseManager._create_advisor_indexes`` בכל עלייה; הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. ראו :ref:`advisor`.
- ``db_styled_shares_index_missing`` — אינדקס של התנהגות על ``styled_shares`` — ה-TTL על ``expires_at`` או הייחודי על ``token``, לפי ``index_name`` — אינו במצב המבוקש. בלי ה-TTL קישורי שיתוף מעוצבים שפקעו נשארים במסד לצמיתות, אף שהם כבר עונים 404; בלי הייחודי ``token`` אינו מובטח למסמך אחד. נשלח מ-``DatabaseManager._create_styled_shares_indexes`` בכל עלייה; הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. המפרט ב-``styled_shares.py``.
- ``db_recycle_bin_ttl_index_missing`` — אינדקס ה-TTL שמרוקן את סל המיחזור אינו במצב המבוקש בקולקציה שב-``collection``. בלעדיו פריטים בסל אינם נמחקים לעולם, והעמוד ``/trash`` ממשיך להציג "נמחק סופית ב-" על תאריכים שעברו. נשלח מ-``DatabaseManager._create_recycle_bin_ttl_indexes`` בכל עלייה ובפקודה ``/recycle_backfill``; הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. המצב הנוכחי נראה בעמוד ``/admin/verify-indexes``, בסעיף ``recycle_bin_ttl``.
- ``db_sync_jobs_index_missing`` — אינדקס של התנהגות על ``sync_jobs`` אינו במקום, לפי ``index_name``: ה-TTL שמוחק ג'ובים ישנים (``SYNC_JOBS_TTL_INDEX``), או הייחודי שמאפשר ג'וב ``running`` אחד לכל ריפו (``SYNC_JOBS_ONE_RUNNING_INDEX``). ``reason`` הוא ``running_duplicates`` כשהייחודי לא נוצר כי יש ריפו עם יותר מג'וב רץ אחד (הריפואים ב-``repos``), ו-``create_failed`` כשהיצירה עצמה נכשלה; אז הסיבה הטכנית נרשמת לפניו באירוע של ``safe_create_index``. בלי ה-TTL ג'ובים ישנים לא נמחקים, ובלי הייחודי שני workers יכולים לסנכרן את אותו ריפו יחד. נשלח מ-``ensure_sync_jobs_indexes`` (``services/repo_sync_service.py``) כשה-worker של הסנכרון עולה, ומ-``scripts/create_repo_indexes.py``. ראו :ref:`code-browser-sync-jobs`.

.. code-block:: json

   {"event":"db_get_latest_version_error","severity":"error","request_id":"a3f2c891","error":"not found"}

Metrics (DB)
------------

כתיבת מדדי הבקשות ל-``service_metrics`` (``_flush_once`` ב-``monitoring/metrics_storage.py``). כל באצ' מסתיים באחד מהאירועים האלה, או בלי אירוע כשהכתיבה הצליחה:

- ``metrics_db_batch_resolved`` — השרת ענה על כל מסמך בבאצ' (``BulkWriteError``), ושום דבר לא חוזר לתור. ``inserted`` נכתבו עכשיו; ``already_stored`` היו שמורים כבר מניסיון קודם שהתשובה שלו אבדה (כפילות על ``_id``); ``dropped`` נזרקו, ו-``dropped_codes`` סופר אותם לפי קוד השגיאה של השרת — ``unknown`` הוא מסמך שהתשובה לא הסבירה; ``write_concern_codes`` הם שגיאות write concern. ברמת ``info`` כששום דבר לא נזרק, ו-``warn`` אחרת.
- ``metrics_db_batch_insert_error`` — הכתיבה נכשלה בתקלה שאחריה אי אפשר לדעת אם נכתבה: ניתוק, אין primary, מגבלת זמן של השרת (``_OUTCOME_UNKNOWN_ERRORS``). הבאצ' חוזר לתור עם ה-``_id`` שלו, כך שהניסיון הבא לא יכתוב פעמיים, והניסיון הבא מגיע אחרי ``METRICS_FLUSH_INTERVAL_SEC``. ``error_type`` הוא שם החריגה.
- ``metrics_db_batch_dropped`` — חריגה מחוץ לתקלות האלה: באג, הרשאה חסרה, מסמך שאי אפשר לקודד. הבאצ' נזרק ולא מנוסה שוב, ברמת ``error``; ``error_type`` בשדה, וה-traceback בשורת לוג נפרדת.

אף אחד מהם אינו מכיל את המסמכים עצמם, רק מספרים וקודים: נתיב הבקשה שבמסמך יכול לשאת טוקן של קישור שיתוף.

.. code-block:: json

   {"event":"metrics_db_batch_resolved","severity":"info","count":8,"inserted":3,"already_stored":5,"dropped":0,"dropped_codes":{},"write_concern_codes":[]}

Web/Share
---------

- ``share_view_error`` — שגיאה בטעינת עמוד שיתוף.
- ``share_view_not_found`` — שיתוף לא נמצא.
- ``share_without_content`` — מסמך שיתוף בלי ``code``, ולכן ``/share/<share_id>`` ו-``/read/share/<share_id>`` מחזירים 404 ולא עמוד ריק. המקרה הצפוי היחיד: שיתוף שנוצר בוובאפ לפני שהשיתוף התחיל לשמור את התוכן המלא. נשלח מ-``_shared_code_or_none`` ב-``webapp/app.py``, עם ``code_type`` ו-``has_source_file`` — ובלי ``share_id``, שהוא הטוקן שפותח את הקישור.
- ``internal_web_started`` — שירות פנימי הועלה.
- ``public_editor_share_created`` — גולש יצר קישור ציבורי מהעורך (``markdown_editor_create_share``), עם ``theme_id`` ו-``markdown_bytes``. בלי המזהה ובלי מפתח המחיקה: הראשון פותח את הקישור, והשני מוחק אותו. ראו :ref:`webapp-markdown-editor-share`.
- ``public_editor_share_rejected`` — יצירה שנדחתה בתקרה הכוללת של האתר (``reason`` = ``daily_limit``, ו-``recent``: כמה קישורים נוצרו בחלון), ברמת ``warning``. סירוב של מגבלת הקצב לכל גולש יוצא באירוע הגורף ``rate_limit_blocked``.
- ``public_editor_share_deleted`` — גולש מחק קישור ציבורי במפתח המחיקה (``markdown_editor_delete_share``).
- ``styled_share_admin_deleted`` — אדמין מחק קישור מעוצב מ-``/admin/styled-shares`` (``admin_delete_styled_share``), ברמת ``warning``, עם ``origin`` — ``public_editor`` לקישור מהעורך הציבורי, ``file`` לקישור של משתמש מחובר. מי מחק — ה-``user_id`` המטושטש שכל שורה בבקשה נושאת (``bind_user_context``), ולא שדה מפורש: שדה שמועבר ל-``emit_event`` נרשם כמו שהוא.

.. code-block:: json

   {"event":"share_view_error","severity":"error","request_id":"a3f2c891","share_id":"abc","error":"invalid"}

Alerts
------

- ``alert_received`` — התקבלה התראה מה-Alertmanager.
- ``alerts_parse_error`` — כשל בפענוח ההתראה.

Web Push
--------

מנוי ותפעול:

- ``push_subscribed`` / ``push_unsubscribed`` — דפדפן נרשם למנוי או הוסר ממנו.
- ``push_subscriptions_cleanup`` / ``push_subscriptions_delete_all`` — ניקוי מנויים מעמוד ההגדרות.
- ``push_deleted_dead_endpoints`` — מנויים שהוסרו אחרי ``404``/``410`` משירות הפוש.
- ``push_legacy_subscriptions_retired`` — מנויים שנמחקו כי נרשמו בכתובת קודמת של ה-WebApp מאותו דפדפן שכבר נרשם בכתובת הנוכחית, עם ``retired`` (כמה) ו-``trigger``: ``subscribe`` כשהמשתמש הפעיל התראות בכתובת הנוכחית, ``sw_report`` כשה-Service Worker של הכתובת הקודמת דיווח. הכלל: :ref:`push-legacy-origin`.
- ``sw_push_report`` — דיווח מה-Service Worker על שלב בטיפול בהתראה.

שליחה של תזכורות פתקים:

- ``push_send_attempt`` — ניסיון שליחה של תזכורת שהגיע זמנה.
- ``push_send_error`` — כשל בשליחה למנוי. נרשם עם ``endpoint_hash`` ולא עם ה-endpoint עצמו, שהוא מזהה מכשיר.
- ``push_send_no_subscriptions`` — למשתמש אין מנוי פעיל.
- ``push_send_missing_vapid_private`` — המסלול המקומי נבחר בלי מפתח VAPID פרטי.

שליחה של אירועי כתיבה מה-MCP:

- ``push_event_send_attempt`` — ניסיון שליחה של אירוע שנרשם על ידי שירות ה-MCP.
- ``push_event_unknown_kind`` — האירוע נושא ``kind`` שגרסת ה-WebApp הזו אינה יודעת לבנות ממנו התראה. הוא מכובה ואינו נשלח, כדי שלא ייבחר בכל סבב מכאן והלאה.
- ``push_event_delivery_exhausted`` — המסירה נכשלה עד תקרת הניסיונות, והאירוע עבר למצב סופי בלי שנשלח. עולה על כשל שאינו ``404``/``410`` — כלומר כזה שאינו מוחק את המנוי ולכן חוזר על עצמו בכל סבב.

בדיקה ידנית:

- ``push_test_result`` / ``push_test_local_error`` / ``push_test_worker_error`` — תוצאות ``POST /api/push/test``.

Jobs
----

- ``job_started`` — הרצת Job התחילה.
- ``job_completed`` — הרצה הסתיימה בהצלחה.
- ``job_failed`` — הרצה נכשלה.
- ``job_skipped`` — הרצה דולגה (מושבת, או כבר רץ).
- ``job_stuck`` — הרצה עברה את סף הזמן ועדיין ``running``.
- ``job_runs_reconciled`` — הרצות שנשארו ממחזיק מנעול קודם נסגרו בעלייה.
  אירוע מסכם אחד לכל פיוס: ``count`` הוא המניין המלא, ‏``job_ids_sample``
  הוא מדגם ולא הרשימה כולה. ראו :doc:`background-jobs-monitor`.
  כשלא נמצא מה לסגור נרשמת שורת לוג באותו שם עם ``count`` אפס — ולא נשלח
  אירוע — כדי ש"רץ ולא מצא כלום" ייראה שונה מ"לא רץ".
- ``jobs_orphan_reconcile_skipped`` — הפיוס לא רץ כלל. ‏``reason`` אומר למה:
  ``no_lock`` (התהליך אינו מחזיק זמן רכישת מנעול, למשל תחת ``LOCK_FAIL_OPEN``)
  או ``no_db`` (אוסף ``job_runs`` לא זמין).
- ``jobs_orphan_reconcile_timed_out`` — הפיוס נחתך אחרי ``RECONCILE_TIMEOUT_SECS``
  (‏``services/job_orphan_reconciler.py``). מה שלא נסגר ממתין לעלייה הבאה.
- ``jobs_orphan_reconcile_failed`` — הפיוס נפל על חריגה; ה-traceback בלוג.
- ``job_run_reconcile_skipped`` — הרצה **אחת** לא נסגרה כי הסטטוס שלה השתנה
  בין השליפה לעדכון (סיימה בעצמה). נספרת ב-``skipped`` של האירוע המסכם.
  השמות ברמת הג'וב פותחים במזהה הג'וב, ``jobs_orphan_reconcile``; השם ברמת
  ההרצה הבודדת פותח ב-``job_run`` — כדי שחיפוש על אחד לא יתפוס את השני בטעות.

דוגמה לאירוע המסכם ``job_runs_reconciled``:

.. code-block:: json

   {"event":"job_runs_reconciled","severity":"warn","count":3,"skipped":0,"truncated":false,"job_ids_sample":["cache_warming","drive_sync"]}

.. _events-repo-mirror-fill:

מילוי ה-mirrors בעליית הוובאפ
-----------------------------

התראה לבוט, ``repo_mirror_fill_failing`` (``ALERT_MIRROR_FILL_FAILING`` ב-``services/repo_sync_service.py``): נשלחת דרך ``emit_internal_alert`` ברמת ``error``, פעם אחת לכל תהליך, כשהניסיון ה-``MIRROR_FILL_ALERT_ATTEMPT`` של המילוי נכשל והמילוי ממשיך לנסות (:ref:`code-browser-mirror-fill`). השדות שלה: ``reason`` — ``db_unavailable`` (המסד לא זמין), ``read_failed`` (המסד לא ענה בקריאה של ``repo_metadata``), ``lock_busy`` (תהליך אחר עדיין ממלא) או ``repos_failed``; ‏``repos`` — הריפואים שהכשל שלהם ינוסה שוב, כש-``reason`` הוא ``repos_failed``; ‏``attempt`` ו-``max_attempts``; ‏``next_attempt_in_seconds``; ו-``pid``. ``alert_type`` הוא אותו שם, וה-runbook באותו שם ב-``config/observability_runbooks.yml`` מסביר מה לבדוק לכל ``reason``.

.. _events-external-request-failure:

בקשה החוצה שנכשלה
------------------

``external_request_failure`` — בקשה דרך ``http_sync.request`` או ``http_async.request`` נכשלה סופית, אחרי הניסיונות החוזרים (:doc:`/resilience`). השדות: ``service`` ו-``endpoint``; ‏``error_signature`` — ``HTTPStatus`` כשהתשובה האחרונה הייתה סטטוס שמנסים עליו שוב, שם המחלקה של החריגה כשהבקשה נפלה בחריגה, או ``RetriesExhausted``/``CircuitOpen``; ו-``retries``. החומרה היא ``error``, ולכן כל אירוע כזה נשלח ל-Sentry דרך ``emit_event``. ב-``http_async`` הקורא יכול להוריד אותה ל-``warning`` עם ``failure_severity`` — ואז האירוע נשאר בלוג. כך עושה הסמפולר של הבוט מול ``/metrics`` של הוובאפ (:ref:`events-webapp-metrics-outage`).

.. _events-webapp-metrics-outage:

השבתה של ``/metrics`` בוובאפ, מנקודת המבט של הבוט
--------------------------------------------------

הסמפולר ``predictive_sampler`` ב-``main.py`` קורא את ``/metrics`` של הוובאפ בכל הרצה (``PREDICTIVE_SAMPLER_INTERVAL_SECS``). כישלון בודד נרשם כ-``external_request_failure`` ברמת ``warning`` ולא מתריע: בכל דיפלוי של הוובאפ יש כישלון כזה, כי לשירות מחובר דיסק קבוע ולכן Render מכבה את המופע הישן לפני שהחדש עולה. ההתראות נשלחות דרך ``emit_internal_alert`` מ-``services/webapp_metrics_outage.py``, ולא דרך Sentry:

- ``webapp_metrics_unreachable`` (``ALERT_UNREACHABLE``), ברמת ``error`` — הקריאה נכשלת ברצף לאורך ``PREDICTIVE_SAMPLER_OUTAGE_ALERT_SECS``. מספר ההרצות הכושלות שנדרש נגזר מהסף ומהתדירות (``required_failures``): הראשונה בזמן 0 והאחרונה בזמן הסף. נשלחת פעם אחת לכל השבתה.
- ``webapp_metrics_recovered`` (``ALERT_RECOVERED``), ברמת ``info`` — הקריאה הצליחה שוב, אחרי ``webapp_metrics_unreachable``. אחריה המונה מתאפס, והשבתה הבאה מתריעה שוב.

השדות של שתיהן: ``alert_type`` (אותו שם), ‏``consecutive_failures``, ‏``outage_seconds`` — מההרצה הכושלת הראשונה, ולכן חסם תחתון, ‏``last_reason`` — ``HTTP <קוד>``, ``circuit_open``, או שם המחלקה של חריגת התחבורה — ו-``threshold_seconds``. מה נספר ככישלון: תשובה שאינה ``200``, או חריגה ש-``http_async.is_transport_error`` מזהה. חריגה אחרת היא באג: ההרצה של הסמפולר נכשלת, והמונה לא זז. ל-``webapp_metrics_unreachable`` יש runbook באותו שם ב-``config/observability_runbooks.yml``.

.. _events-telegram-polling-health:

ה-polling של הבוט מול טלגרם
---------------------------

הבוט מקבל עדכונים ב-long polling: ``run_polling`` של python-telegram-bot קורא ל-``getUpdates`` שוב ושוב, ועל תקלת רשת מנסה שוב בעצמו. ההחלטה מה מדווח ואיך — ב-``services/telegram_polling_health.py``, ובקוד שמחובר אליו ב-``main.py``:

- **כשל בודד** של ``getUpdates`` שהוא תקלת רשת (``is_transient_polling_error``) נרשם ב-``error_handler`` ברמת ``warning``, בשורה אחת שמתחילה ב-``telegram polling: transient getUpdates failure`` ובלי traceback. לכן הוא לא נפתח כ-issue ב-Sentry (``LoggingIntegration`` פותח issue מ-``error`` ומעלה). תקלת רשת: ``NetworkError`` שהסיבה שלו היא ניתוק או כשל חיבור, או תשובת סטטוס מטלגרם שאין לה מחלקה משלה — בפועל 5xx, כמו ``502 Bad Gateway``. כש-5xx מגיע עם גוף HTML (מ-proxy או CDN לפני טלגרם), ``PollingHeartbeatRequest`` מפענח אותו בלי השורה ש-python-telegram-bot כותב ברמת ``ERROR`` על גוף שאינו JSON — אחרת השורה הזו הייתה נפתחת כ-issue לפני הסיווג. הגוף נשאר בהודעה של ה-``warning``. על כל תשובה אחרת שאינה JSON, השורה של PTB נשארת.
- **מה נשאר** ``error``: כל שגיאה שלא הגיעה מה-polling — מטיפול בעדכון, מג'וב, או ממשימה של ``application.create_task`` — גם כשהיא ``NetworkError``. ומה-polling עצמו: ``BadRequest`` (תשובת 400 — אנחנו שלחנו פרמטר שגוי), ``Conflict``, ``Forbidden``, ו-``NetworkError`` שעוטף באג בשכבת ה-HTTP (``Unknown error in HTTP implementation``). הפירוט, והתנאים בדיוק, ב-docstring של ``is_transient_polling_error``.
- **השבתה** — אף ``getUpdates`` לא הצליח לאורך ``TELEGRAM_POLLING_STALL_ALERT_SECS``. בקשת ה-HTTP של ``getUpdates`` (``PollingHeartbeatRequest``) רושמת כל תשובה תקינה של Bot API — ``ok`` אמת ו-``result`` שהוא רשימה (``is_successful_get_updates_payload``). סטטוס 2xx לבדו אינו הצלחה: proxy שמחזיר 200 עם דף HTML לא מוסר עדכונים לבוט, ואילו היה נספר, ההתראה לא הייתה יוצאת לעולם. הג'וב ``telegram_polling_watchdog`` (``WATCHDOG_JOB_NAME``) בודק את הזמן מאז ההצלחה האחרונה. המדידה היא מההצלחה ולא מספירת שגיאות, כי ב-python-telegram-bot 22.5 timeouts לא מגיעים ל-``error_handler`` בכלל, ואין לספרייה שום אות על הצלחה. ``tests/test_telegram_polling_ptb_contract.py`` מקבע את שתי העובדות האלה מול הספרייה המותקנת. המדידה מתחילה כשהג'וב נרשם ב-``setup_bot_data``, רגע לפני שה-polling מתחיל, ולא כשהבוט נבנה.

ההתראות נשלחות דרך ``emit_internal_alert``, ולא דרך Sentry:

- ``telegram_polling_stalled`` (``ALERT_STALLED``), ברמת ``error`` — הבדיקה הראשונה של הג'וב שבה עבר הסף. נשלחת פעם אחת לכל השבתה. בזמן השבתה של טלגרם השליחה לטלגרם עצמה כנראה תיכשל, וההתראה נשמרת במסד ומופיעה במסך ה-Observability.
- ``telegram_polling_recovered`` (``ALERT_RECOVERED``), ברמת ``info`` — ``getUpdates`` הצליח שוב אחרי ``telegram_polling_stalled``. אחריה השבתה הבאה מתריעה שוב.

השדות של שתיהן: ``alert_type`` (אותו שם), ‏``stalled_seconds`` — מההצלחה האחרונה, בהשבתה עד הבדיקה ובחזרה עד ההצלחה הראשונה, ‏``last_error`` — השגיאה האחרונה שה-polling דיווח עליה באותה השבתה, מנוקה מסודות (``redact_bot_token``), או ריק כשלא דווחה אף שגיאה — בדרך כלל השבתה של timeouts בלבד — ו-``threshold_seconds``. ל-``telegram_polling_stalled`` יש runbook באותו שם ב-``config/observability_runbooks.yml``.

.. _drive-events:

Google Drive
------------

לבוט ולוובאפ יש חיבור Drive נפרד (ראו :ref:`drive-owner`).

חיבור, ניתוק ותזמון בוובאפ (``webapp/drive_auth.py``, ‏``webapp/drive_backup_api.py``):

- ``webapp_drive_connected`` — החיבור של הוובאפ נשמר, אחרי חזרה תקינה מגוגל.
- ``webapp_drive_disconnected`` — החיבור של הוובאפ נמחק. החיבור של הבוט לא משתנה.
- ``webapp_drive_schedule_set`` — נקבע תזמון גיבוי לוובאפ (``schedule``).
- ``webapp_drive_auth_failed`` — חיבור לא התחיל, כי ה-state לא נשמר במסד (``reason``: ``state_store_failed``). המשתמש מקבל שגיאה ולא נשלח לגוגל.
- ``webapp_drive_callback_rejected`` — חזרה מגוגל שנדחתה. ``reason`` אומר למה, ו-``user_id`` מצורף כשיש משתמש ב-session. ‏state, ‏code, טוקנים וגוף התשובה של גוגל לא נרשמים — ``tests/test_webapp_drive_oauth_state.py`` בודק את זה אחרי כל טסט בקובץ.

הסיבות ב-``webapp_drive_callback_rejected`` (הרשימה מושווית לקוד ב-``tests/test_webapp_drive_oauth_state.py``):

.. drive-rejection-reasons:start

- ``session_missing`` — אין משתמש מחובר ב-session.
- ``state_missing`` — החזרה הגיעה בלי state.
- ``state_check_failed`` — שגיאת מסד בבדיקת ה-state.
- ``state_not_found_or_expired`` — ה-state לא שייך למשתמש הזה, כבר נוצל, או שפג תוקפו.
- ``google_error`` — גוגל החזיר שגיאה. הקוד שלה ב-``google_error``, או ``unrecognized`` כשהוא לא בצורה של קוד OAuth.
- ``code_missing`` — החזרה הגיעה בלי code.
- ``token_exchange_failed`` — החלפת ה-code בטוקנים נכשלה: ``error_type`` כשלא הגענו לגוגל, או ``http_status`` ו-``google_error`` כשגוגל ענה בשגיאה.
- ``token_response_invalid`` — תשובת הטוקנים אינה אובייקט JSON: לא JSON בכלל, או JSON שאינו אובייקט (``http_status``).
- ``no_access_token`` — בתשובת הטוקנים אין ``access_token``.
- ``save_failed`` — שמירת הטוקנים במסד נכשלה.

.. drive-rejection-reasons:end

.. code-block:: json

   {"event":"webapp_drive_callback_rejected","severity":"warn","reason":"token_exchange_failed","user_id":123456789,"http_status":400,"google_error":"invalid_grant"}

גיבוי בוובאפ (``webapp/backup_scheduler.py``):

- ``webapp_drive_backup_failed`` — גיבוי Drive של הוובאפ, מתוזמן או "גבה עכשיו", לא הועלה. ``reason`` הוא אחד מ-``FAILURE_*`` ב-``webapp/backup_scheduler.py``:

  - ``auth_required`` — גוגל דחה את החיבור (``invalid_grant``, או חיבור בלי refresh token), עם ``oauth_error``. זה מצב סופי: מסך ההגדרות מבקש להתחבר מחדש, והתזמון מושהה עד שמתחברים (:ref:`drive-check-connection`).
  - ``connection_failed`` — בדיקת החיבור לא עברה מסיבה אחרת: ``connection_status`` הוא ``transient`` (תקלת רשת או תשובה שגוגל סימן לניסיון חוזר) או ``unknown`` (למשל ``invalid_client``, תקלת הגדרות), ו-``oauth_error`` כשיש.
  - ``storage_full`` — אין מקום ב-Google Drive של המשתמש (``storageQuotaExceeded``). הכרטיס בהגדרות מציג "אין מקום ב-Google Drive".
  - ``upload_failed`` — ההעלאה לא החזירה מזהה קובץ, מכל סיבה אחרת. הסיבה בשורת הלוג ``drive_call_failed`` של ``services/google_drive_service.py``.
  - ``exception`` — חריגה לא צפויה, עם ``error_type``. גם ייצוא שלא הצליח לקרוא את כל הנתונים נכנס לכאן, למשל ``BackupReadFailed``.

  ברמת ``warn``: בגיבוי מתוזמן, כשל שאינו ``auth_required`` מנוסה שוב אחרי המתנה שגדלה (``_record_failed_attempt``), עד ``RETRY_MAX_ATTEMPTS`` ניסיונות. ב"גבה עכשיו" אין ניסיון חוזר: התוצאה מוצגת למשתמש (``manual_backup_error`` ב-``/api/drive/backup-status``).

- ``webapp_backup_retries_exhausted`` — גיבוי מתוזמן של הוובאפ נכשל ``attempts`` פעמים ברצף (``RETRY_MAX_ATTEMPTS``), ועבר למועד הרגיל הבא של התזמון במקום לנסות שוב. ``target`` הוא ``drive`` או ``disk``. נשלח פעם אחת לכל רצף כשלים, כשהמונה (``consecutive_failures``) מתאפס.
- ``webapp_drive_backups_trashed`` — אחרי גיבוי שעלה, ``trashed`` גיבויים ישנים עברו לפח של Drive (:ref:`backup-flow-drive-cleanup`). לא נשלח כשלא היה מה להעביר.
- ``webapp_drive_cleanup_failed`` — הניקוי שאחרי הגיבוי נכשל, ברמת ``warn``. הגיבוי עצמו עלה ותוצאתו לא משתנה, והגיבוי הבא מנסה לנקות שוב. ``reason`` הוא אחד מ-``CLEANUP_*`` ב-``webapp/backup_scheduler.py``:

  - ``prefs_read_failed`` — העדפות ה-Drive של המשתמש לא נקראו מהמסד, או שאין בהן מזהה תיקייה. בלעדיהן לא יודעים כמה לשמור ואיפה, ולכן לא נוגעים בכלום.
  - ``list_failed`` — הרשימה מ-Drive לא הושלמה, ולכן לא נוגעים בכלום. הסיבה בשורת הלוג ``drive_call_failed``.
  - ``trash_failed`` — ``failed`` גיבויים לא עברו לפח. אחרים באותו סבב אולי כן, ואז נשלח גם ``webapp_drive_backups_trashed``.
  - ``exception`` — חריגה לא צפויה; ה-traceback בלוג.

התפריט והגיבוי המתוזמן בבוט (``handlers/drive/menu.py``, ‏``main.py``). ה-jobs של הגיבוי המתוזמן נוצרים בזיכרון בלבד, ו-``drive_reschedule`` ב-``main.py`` בונה מחדש מהתזמון השמור במסד כל job שחסר — בכל עלייה, כשכולם חסרים, ושוב בכל סבב שלו:

- ``drive_handler_ready`` — ה-handler של תפריט ה-Drive (``GoogleDriveMenuHandler``) נוצר ונשמר ב-``bot_data`` בעליית הבוט.
- ``drive_schedule_job_set`` — נוצר job של גיבוי מתוזמן למשתמש (``_ensure_schedule_job``): ``key`` התזמון, ``interval_s`` המרווח, ``first_s`` השניות עד ההרצה הראשונה ו-``planned_next`` מועד ההרצה.
- ``drive_schedule_job_setup_failed`` — יצירת ה-job נכשלה (``key``, ``error``).
- ``drive_schedule_job_cancelled`` — המשתמש כיבה את התזמון בתפריט.
- ``drive_schedule_job_missing`` — למשתמש יש תזמון פעיל בהעדפות ואין לו job בזיכרון, וה-job נוצר מחדש (``ensure_schedule_job_if_missing``).
- ``drive_reschedule_jobs_run`` — סיכום הרצה של ``drive_reschedule`` ב-``main.py``, שמשחזר את ה-jobs של התזמונים הפעילים: ``scanned``, ‏``total`` (עם תזמון תקף), ‏``recreated``, ‏``skipped``.
- ``drive_reschedule_handler_restored`` — ה-handler חסר ב-``bot_data`` ושוחזר מהעותק שעל ה-application (``source``).
- ``drive_scheduled_backup_start`` — גיבוי מתוזמן התחיל.
- ``drive_scheduled_backup_result`` — תוצאת הגיבוי המתוזמן (``ok``), ברמת ``warn`` כשהוא נכשל.
- ``drive_scheduled_backup_auth_required`` — הגיבוי המתוזמן נכשל, ואי אפשר לבנות שירות Drive מהטוקנים השמורים; המשתמש קיבל בקשה להתחבר מחדש.
- ``drive_scheduled_backup_update_prefs`` — נשלח אחרי כל גיבוי מתוזמן, עם הזמנים שנשלחו לשמירה בהעדפות של הבוט (``next_at``, ``last_at``, ``last_full_at``). התוצאה של השמירה עצמה לא נבדקת שם, ולכן האירוע אינו ראיה שהזמנים נשמרו.
- ``drive_scheduled_backup_update_prefs_failed`` — חריגה בבלוק שמעדכן את הזמנים (``error``).
- ``drive_scheduled_backup_error`` — חריגה לא צפויה בהרצת הגיבוי המתוזמן (``error``); ה-traceback בלוג.

שגיאות מסד בחיבור ובהעדפות, של שני השירותים (``database/repository.py``):

- ``db_save_drive_tokens_error`` / ``db_get_drive_tokens_error`` / ``db_delete_drive_tokens_error`` / ``db_save_drive_prefs_error`` / ``db_get_drive_prefs_error`` — ``owner`` אומר של איזה שירות החיבור (``bot`` או ``webapp``).
- ``db_get_users_with_active_drive_schedule_error`` — שגיאת מסד בשליפת המשתמשים שיש להם תזמון פעיל. השליפה היא של התזמון של הבוט בלבד.

.. _docs-index-events:

אינדקס התיעוד
-------------

מעבר האינדוקס של אתר התיעוד (``services/docs_index_service.py``, ראו :ref:`docs-index`) ועמוד האדמין שלו. השדות של מעבר הם של המעבר הזה בלבד, ולא מצטברים: ``run_id``; ‏``trigger`` — מי ביקש אותו (``TRIGGERS`` במודול); ‏``status`` ו-``code`` (``STATUS_*``, ומהקובץ ``EXPORT_*`` של ``services/docs_export_client.py``, או ``CODE_*`` של המעבר); ‏``source_commit`` של הקובץ שנקרא; ‏``embedded`` — כמה נתחים הוטמעו; ‏``deleted_chunks``, ‏``deleted_sections`` ו-``deleted_pages`` — כמה נמחקו, לפי קריאה חוזרת; ‏``deletions_spared`` — מחיקות שנחסכו כי הקובץ לא הכיר אף רשומה במסד; ‏``chunk_count`` — כמה נתחים במסד אחרי המעבר; ו-``user_id`` כשאדמין ביקש את המעבר.

- ``docs_index_pass`` — כל מעבר שהסתיים, בכל סטטוס.
- ``docs_index_awaiting_approval`` — מעבר אוטומטי עצר לאישור: מילוי ראשון או החלפת מודל, יותר מ-``APPROVAL_THRESHOLD_CHUNKS`` נתחים להטמעה, או תוכנית שהשתנתה מאז שאושרה. ``code`` אומר איזה מהם.
- ``docs_index_quota_paused`` — Gemini החזיר 429, והמעבר עצר. ``detail`` הוא הסטטוס וההודעה של Google, בתקרת אורך. ברמת ``warning``.
- ``docs_index_failed`` — מעבר נכשל, ברמת ``error``. ``code`` הוא הסיבה ו-``detail`` הפירוט. שני מקרים נשלחים עם שדות אחרים: ``lease_lost`` — ה-lease עבר למריץ אחר, והמעבר עצר בלי לכתוב עוד; ברמת ``warning``, ועם ``run_id`` בלבד. ``unexpected_error`` — חריגה שהמעבר לא צפה; ``detail`` הוא שם המחלקה בלבד, וההודעה וה-traceback בלוג.
- ``docs_index_admin_action`` — פעולה בעמוד האדמין: ``action`` הוא הכפתור, ``result`` מה שחזר, ו-``user_id`` מי לחץ.
- ``docs_extract`` — "חלץ" בחיפוש בתיעוד הסתיים (``services/docs_extract_service.py``, ראו :ref:`global-search-docs`). השדות שלו משלו: ``outcome`` — ``found``, ``not_found`` או ``failed`` (``OUTCOME_*`` במודול); ``code`` — הקוד של הכשל, או ``null``; ``model`` — המודל מההגדרות, או ``null`` כשהן לא מוגדרות; ו-``duration_ms``. כשל נשלח ברמת ``warning``. השאלה ותשובת המודל אינן נכנסות לאירוע.

התראה לבוט, ``docs_index_approval_needed`` (``ALERT_APPROVAL_NEEDED``): נשלחת דרך ``emit_internal_alert`` כשהאינדקס *נכנס* להמתנה לאישור — במסמך המצב לא הייתה ``approval`` לפני הכתיבה של המעבר — ולא בכל מעבר שעוצר, כמו ``docs_index_awaiting_approval``. השדות שלה: ``reason`` (ה-``code`` של המעבר), ``chunks_to_embed``, ``approval_threshold``, ``source_commit`` של הקובץ שנבדק, ו-``indexed_commit`` — הקומיט שהאינדקס נכון אליו, כשיש כזה. ``alert_type`` הוא אותו שם, וה-runbook באותו שם ב-``config/observability_runbooks.yml`` נותן לה שורת Quick Fix לעמוד האדמין.

.. code-block:: json

   {"event":"docs_index_pass","severity":"info","run_id":"5f0c1d2e","trigger":"deploy","status":"complete","code":null,"source_commit":"990a666a91fd2c821c6718f8f655e245eb80fc90","embedded":12,"deleted_chunks":1,"deleted_sections":1,"deleted_pages":0,"deletions_spared":0,"chunk_count":2310}

.. _events-file-ask:

שאל את המסמך
------------

השאלה למודל מתוך תצוגת ה-Markdown (``services/file_ask_service.py``, ראו :ref:`md-ask`).

- ``file_ask`` — שאלה הסתיימה, בכל תוצאה. אותם שדות כמו ``docs_extract``, כי שניהם נבנים ב-``outcome_event_fields`` של ``services/llm_call.py``: ``outcome`` — ``found``, ``not_found`` או ``failed``; ``code`` — הקוד של הכשל (למשל ``file_too_large``, ``ask_timeout``, ``ask_bad_answer``), או ``null``; ``model`` — המודל מההגדרות, או ``null`` כשהן לא מוגדרות או חלקיות; ו-``duration_ms``. כשל נשלח ברמת ``warning``. השאלה, המסמך ותשובת המודל אינם נכנסים לאירוע, וגם לא המזהה של הקובץ.

.. code-block:: json

   {"event":"file_ask","severity":"info","outcome":"found","code":null,"model":"my-model-name","duration_ms":4210}

.. _events-file-summary:

סכם את המסמך
------------

הסיכום מתוך תצוגת ה-Markdown (``services/file_summary_service.py``, ראו :ref:`md-summary`).

- ``file_summary`` — בקשה לסיכום הסתיימה בתוצאה צפויה: סיכום, או כשל שממופה ל-``FileSummaryError``. חריגה לא צפויה (באג, למשל כשל של המסד שאינו "לא זמין" או "איטי") עולה בלי אירוע, וגם מה שהנתיב דוחה לפני השירות — ``not_premium``, ``json_required``, ``invalid_json`` ו-429 של מגבלת הקצב. השדות של ``outcome_event_fields`` ב-``services/llm_call.py``, כמו ``file_ask``: ``outcome`` — ``summarized`` או ``failed``; ``code`` — הקוד של הכשל (למשל ``file_too_large``, ``summary_timeout``, ``summary_incomplete``), או ``null``; ``model`` — המודל מההגדרות, או ``null`` כשהן לא מוגדרות או חלקיות; ``duration_ms``. ובנוסף ``detail_level`` — רמת הפירוט שנבחרה (``concise``, ``balanced`` או ``detailed``), או ``null`` כשהבקשה נדחתה לפני שהרמה נבדקה או בגלל הרמה עצמה. **לא** ``level``: זה השדה שבו ``structlog`` כותב את רמת הלוג. כשל נשלח ברמת ``warning``. ההנחיות, המסמך והסיכום אינם נכנסים לאירוע, וגם לא המזהה של הקובץ.

.. code-block:: json

   {"event":"file_summary","severity":"info","outcome":"summarized","code":null,"model":"my-model-name","duration_ms":53400,"detail_level":"balanced"}

.. _events-editor-tidy:

תעשה סדר
--------

הסידור של הטקסט בעורך הציבורי (``services/editor_tidy_service.py``, ראו :ref:`webapp-markdown-editor-tidy`).

- ``editor_tidy`` — בקשה לסידור הסתיימה בתוצאה צפויה: טקסט מסודר, "אין מה לשנות", או כשל שממופה ל-``EditorTidyError``, כולל סירוב בגלל מכסה (``daily_quota_reached``, ``guest_ceiling_reached``, ``quota_unavailable``). חריגה לא צפויה עולה בלי אירוע, וגם מה שהנתיב דוחה לפני השירות — ``json_required``, גוף גדול מדי או בצורה אחרת, ו-429 של מגבלת הקצב. השדות של ``outcome_event_fields`` ב-``services/llm_call.py``, כמו ``file_summary``: ``outcome`` — ``tidied`` או ``failed``; ``code`` — הקוד של הכשל, או ``null``; ``model``; ``duration_ms``. ובנוסף ``unchanged`` — האם התשובה הייתה שאין מה לשנות, או ``null`` בכשל. שיעור גבוה של ``true`` על טקסטים מבולגנים אומר שהמודל מקצר לעצמו את הדרך. כשל נשלח ברמת ``warning``. הטקסט, התשובה וההנחיה אינם נכנסים לאירוע, וגם לא המזהה או הכתובת של הגולש.

.. code-block:: json

   {"event":"editor_tidy","severity":"info","outcome":"tidied","code":null,"model":"my-model-name","duration_ms":8200,"unchanged":false}

.. _events-sticky-notes:

פתקים דביקים
-------------

האירועים של ``webapp/sticky_notes_api.py``. כולם נושאים ``user_id``; תוכן הפתק ושמו אינם נכנסים לאף אירוע.

- ``sticky_note_created`` — פתק נוצר. לצד ``user_id`` — המזהה של היעד: ``file_id``, ``board_id`` או ``repo_name``, לפי סוג הפתק.
- ``sticky_note_updated`` — פתק עודכן (``note_id``).
- ``sticky_note_deleted`` — פתק נמחק (``note_id``), ``threads_deleted``: כמה שרשורי תגובות נמחקו איתו, ו-``reminders_deleted``: כמה מסמכי תזכורת נמחקו איתו. כל אחד מהם ``null`` כשהמחיקה שלו נכשלה והפתק עצמו כבר נמחק (:ref:`sticky-notes-reminder-state`).
- ``sticky_note_archived`` — פתק הועבר לארכיון (``note_id``), ו-``threads_resolved``: כמה שרשורים פתוחים נסגרו, או ``null`` כשהסגירה נכשלה וההעברה עצמה נשארה (:ref:`sticky-notes-archive`).
- ``sticky_note_moved_to_board`` — פתק עבר ללוח אחר (``note_id``): ``source`` הוא ``board`` (מלוח) או ``archive`` (החזרה מהארכיון), ו-``title_changed`` אומר אם השם קיבל סיומת כי היה תפוס בלוח היעד. נשלח רק כשההעברה הזו נכתבה, ולא על "כבר בלוח הזה" (:ref:`sticky-notes-move-board`). מחיקת לוח והחזרת יתומים אינן שולחות אותו.
- ``sticky_note_files_page_pinned`` — פתק לוח ננעץ לראש עמוד הקבצים (``note_id``). נשלח רק כשהנעיצה הזו נכתבה, ולא על "כבר נעוץ" (:ref:`sticky-notes-files-page-pin`).
- ``sticky_note_files_page_unpinned`` — הנעיצה הוסרה (``note_id``). נשלח רק כשההסרה הזו נכתבה, ולא על "כבר לא נעוץ".
- ``sticky_note_decision_stamp_cleared`` — המשתמש כיבה את החותמת "הוחלט בלעדיך" על פתק (``note_id``). נשלח רק כשהכיבוי הזה נכתב, ולא על "כבר כבויה" ולא כשסוכן הדליק שוב בינתיים (:ref:`sticky-notes-decision-stamp`). ההדלקה, ב-MCP, אינה שולחת אירוע, כמו שאר הכתיבות של פתקים שם.
- ``note_reminder_set`` — נקבעה תזכורת לפתק מהוובאפ (``note_id``). נפלט בראוט, אחרי שהכתיבה המשותפת (``note_reminder_store.arm_note_reminder``) הצליחה. תזכורת שסוכן קבע או ביטל דרך שירות ה-MCP אינה פולטת אירוע: כמו כל כתיבה שם, היא נראית בשורת הלוג של תור הכתיבה (שם הכלי, זמן ההמתנה וזמן הריצה) ובאנליטיקס של ה-MCP, ולא ב-``emit_event`` (:ref:`mcp-note-reminder`). גם ביטול מהוובאפ אינו פולט אירוע.
- ``sticky_note_task_not_applied`` (``error``) — סימון צ'קבוקס שהמסד לא החיל (``note_id``).
- ``sticky_notes_<פעולה>_error`` (``anomaly``) — כשל בראוט, עם ``error``. הפעולה היא שם המסלול, למשל ``list``, ``create`` או ``search``.

Repo Analyzer
-------------

- ``repo_analysis_start`` / ``repo_analysis_parsed`` / ``repo_analysis_done``
- ``repo_analysis_error`` — כשל בניתוח ריפו.

Business
--------

- ``business_metric`` — אירוע ביזנס כללי (למשל ``file_saved``/``search``/``github_sync``).

.. note::
   עדיף לציין מזהי משאבים עקביים (``resource:{type,id}``) ולשמור על ``msg_he`` קצר וברור.
