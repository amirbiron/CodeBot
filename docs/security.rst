:summary: ניקוי טוקנים וסודות מלוגים, מחריגות ומ-Sentry, למה גוף הבקשה לא נשלח ל-Sentry, מאיפה לוקחים את כתובת הגולש, הרצת קוד ב-Playground, הכותרת X-Content-Type-Options: nosniff בתשובות של הוובאפ, ודוגמאות להצפנת טוקנים, ל-CSRF ולמגבלת קצב.

Security Guide
==============

סודות ופרטיות
--------------

ניקוי טוקן הבוט מלוגים, חריגות ו‑Sentry
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

כתובות ה‑API של טלגרם נבנות כ‑``https://api.telegram.org/bot<TOKEN>/method`` —
כלומר **כל טקסט שנגזר מכתובת כזו נושא את הטוקן במלואו**: הודעת חריגה, שורת לוג,
traceback או אירוע Sentry. בעקבות אירוע אבטחה (אוגוסט 2026) קיימת נקודת ניקוי
מרכזית ב‑``telegram_api``:

- ``redact_bot_token(text)`` — מנקה טוקן ממחרוזת בודדת.
- ``redact_bot_token_deep(obj)`` — מנקה מבנה מקונן שלם (dict כולל מפתחות, list,
  tuple/namedtuple, set, bytes, ואובייקטים זרים שהייצוג שלהם נושא טוקן). עמיד
  למבנים מעגליים, וכשל ניקוי מחזיר placeholder — לעולם לא את הערך הגולמי.

השכבות שנשענות על הנקודה הזו:

- ``TelegramAPIError`` מנקה את ``url``/``description``/``payload`` **בהשמה**, כך
  שכל מקומות הקריאה מכוסים בלי לגעת בהם — כולל כאלה שיתווספו בעתיד.
- ``SensitiveDataFilter`` (ב‑``utils``) מנקה את ההודעה **ואת ה‑traceback** דרך
  רשימת דפוסים אחת (טלגרם, GitHub, Bearer). ``exc_info`` נשמר — ה‑Formatter
  משתמש בקאש ``exc_text`` המנוקה, ו‑Sentry מנקה את החריגה המובנית בעצמו.
- ``before_send`` בבוט (``observability``) ובוובאפ הוא **fail-closed**: אם
  הניקוי נכשל, האירוע נזרק ונרשמת אזהרת ``sentry_redaction_failed`` — עדיף
  לאבד אירוע מאשר להדליף טוקן.

כללים לקוד חדש:

- אין לשרשר URL של Bot API לתוך הודעת שגיאה או לוג כמות שהוא — להעביר דרך
  ``redact_bot_token`` קודם.
- סוג סוד חדש דורש עדכון בשתי נקודות: ``SensitiveDataFilter._PATTERNS`` (מכסה
  הודעות לוג ו‑traceback) **וגם** נקודת הניקוי ב‑``telegram_api`` (מכסה חריגות
  ו‑before_send של Sentry). עדכון של אחת בלבד משאיר את המסלול השני חשוף.
- הטסטים ב‑``tests/test_telegram_token_redaction.py`` נועלים את ההתנהגות; שינוי
  במנגנון חייב לעבור אותם.

.. _security-sentry-request-body:

מה הוובאפ לא שולח ל‑Sentry
~~~~~~~~~~~~~~~~~~~~~~~~~~

הניקוי שלמעלה מוצא טוקנים לפי הצורה שלהם. טקסט של משתמש, חיפוש או כתובת IP אין להם צורה, ולכן הם לא נכנסים לאירוע מלכתחילה. נמדד ב‑25.12.2026, כש‑Sentry נדלק בוובאפ לראשונה: עם ההגדרות הרגילות של הספרייה יצאו תוכן של קבצים, מה שהגולש חיפש, כתובת ה‑IP שלו, וחתימת ההתחברות של טלגרם, שתקפה לשעה. ההגדרות ב‑``sentry_sdk.init`` שב‑``webapp/app.py``, והפונקציות ב‑``webapp/sentry_privacy.py``:

- **גוף הבקשה** — ``max_request_body_size="never"``, גם בבוט (``observability.py``). בלי ההגדרה, Sentry מצרף לכל אירוע את גוף ה‑JSON של הבקשה, עד 10KB — ולא רק לשגיאה: גם לדגימת הביצועים (``traces_sample_rate``) של בקשה שהצליחה.
- **פרטי הבקשה** — ``without_visitor_details`` משאירה את הכתובת בלי מה שאחרי ``?``, את השיטה, ואת הכותרות שב‑``KEPT_HEADERS``. זו רשימה של מה שמותר, ולכן כותרת חדשה עם כתובת IP או סוד לא יוצאת מאליה.
- **ערכי המשתנים של ה‑stack** — ``include_local_variables=False``. הם גם התוכן של הקבצים של המשתמשים. מה שנשאר בשגיאה: הסוג, ההודעה, השורות בקוד, ושורות הלוג שלפניה. **בבוט הם כן יוצאים.**
- **הודעות של ספק המודל** — ``unwanted_integrations`` מכבה את האינטגרציה של OpenAI, ש‑Sentry מדליק לבד. היא שולחת כל שגיאה של הספק כמו שהיא, וההודעה יכולה לצטט את מה שנשלח אליו. הכשל עצמו נרשם בלוג ובאירוע של כל כלי.
- **הודעת השגיאה, בנתיב של "תעשה סדר"** — ``hide_request_text``, לבקשה הזו בלבד: באג שנופל על הטקסט יכול לצטט אותו. מי שמוסיף נתיב שמקבל טקסט פרטי וצריך את אותה הגנה חייב לקרוא לה בעצמו, לפני שהוא קורא את הגוף.

``tests/test_webapp_sentry.py`` מריץ את האפליקציה עם ה‑``init`` שלה, שולח מילת סוד בכל אחת מהדרכים האלה, ומחפש אותן בכל מה שהיה נשלח. בהרצות הבקרה, בלי הגנה אחת בכל פעם, המילה שלה נמצאת.

.. _security-sentry-redis-keys:

המעקב של Sentry אחרי Redis כבוי, גם בבוט
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

האינטגרציה של Redis כבויה בשני השירותים: ``sentry_integrations_off_everywhere`` ב-``observability.py``, שגם ``init_sentry`` של הבוט וגם ``unwanted_integrations`` של הוובאפ קוראים לה. Sentry מדליק אותה לבד כשהספרייה של Redis מותקנת, ואז כל ``GET``, ``SETEX`` או ``TTL`` נרשם עם המפתח המלא, גם בדגימת ביצועים של בקשה שהצליחה וגם בשורות שלפני שגיאה.

**מפתח של Redis הוא טקסט.** ב-``@cached`` הוא נבנה מהארגומנטים של הפונקציה (``CacheManager._make_key``), ולכן יש בו מה שחיפשו ושמות של קבצים. במפתח של מגבלת הקצב יש את כתובת ה-IP של גולש שלא מחובר. ``clear_stale``, תחזוקת הקאש, עוברת על כל המפתחות ב-Redis, ולכן ריצה אחת שלה בתוך בקשה שנדגמה, ב-25.12.2026, שלחה יותר ממאה מפתחות, כמעט כולם עם כתובת IP. תוקן ב-31.12.2026.

**למה כיבוי ולא ניקוי.** למפתח אין צורה שאפשר לזהות, וכל פונקציה חדשה בקאש מוסיפה מפתח מסוג חדש. ניקוי היה רשימה שצריך לזכור לעדכן.

**מה הולך לאיבוד:** ב-Sentry לא רואים כמה זמן לקחו הפניות ל-Redis. את הזמן של פעולות הקאש מודדת המטריקה ``cache_op_duration_seconds``.

**מה הכיבוי לא מכסה: שורות לוג.** Sentry מצרף לשגיאה את שורות הלוג שלפניה, ומפתח שנכתב בשורה כזו יוצא איתה. זה קורה למשל אחרי ``/debug_cache``, הפקודה של מנהלים שרושמת בלוג לזמן קצוב את המפתחות של פעולות הקאש (``CacheManager._debug_log``), וכשמנהל מוחק מפתח ב-:ref:`Cache Inspector <webapp-cache-inspector>`.

.. _security-visitor-ip:

כתובת ה‑IP של הגולש
--------------------

**הכתובת נלקחת מ‑**\ ``CF-Connecting-IP``\ **, ולא מ‑**\ ``X-Forwarded-For``. הקריאה ב‑``visitor_network`` (``webapp/visitor_ip.py``), וקוד חדש שסופר או מגביל לפי כתובת משתמש בה.

- ``X-Forwarded-For`` **בשליטת הגולש.** Cloudflare מוסיף כתובת בסוף הרשימה, ולכן השמאלית היא מה שהגולש כתב. ``_client_rate_key``, המפתח של Flask‑Limiter, עוד קורא אותה — הבאג בפתק "K2: מגבלת הקצב לפי IP עקיפה" בלוח issues ב‑CodeKeeper.
- ``CF-Connecting-IP`` **נכתבת על ידי Cloudflare**, עם הכתובת שהתחברה אליו. נמדד מול האתר החי ב‑25.12.2026: התשובות של ``codekeeper.dev`` ושל שירות ב‑``onrender.com`` נושאות ``server: cloudflare`` ו‑``x-render-origin-server``, כלומר עברו דרך Cloudflare; ובקשה שבה הלקוח כתב ``CF-Connecting-IP`` בעצמו נדחתה אצל Cloudflare ב‑403 (``error code: 1000``), ולא הגיעה לאפליקציה.
- **מה לא נמצא כתוב.** בתיעוד של Cloudflare ושל Render (נקרא באותו יום) אין משפט שמבטיח שכותרת כזו מהגולש נדרסת או נדחית, או שכל התנועה לשירות עוברת דרך Cloudflare. לכן ההסתמכות היא על המדידה, ומי שמעביר את השירות לתשתית אחרת מודד שוב.
- **כתובת IPv6 נספרת לפי הרשת שלה** (``/64``), כי לחיבור ביתי אחד יש אינסוף כתובות.
- **כשהכותרת חסרה או פגומה** הפונקציה מחזירה ``None``, והקורא מחליט. התקרה של "תעשה סדר" מדלגת אז על הספירה לכתובת, עם אזהרה בלוג בלי הכתובת (:ref:`webapp-markdown-editor-ai-quota`).
- **הכתובת לא נשמרת ולא נרשמת:** המפתח במסד הוא HMAC של התאריך והכתובת, ולכן הוא מתחלף כל יום.

הרצת קוד (Code Execution Playground)
------------------------------------
ה‑WebApp כולל Playground בכתובת ``/tools/code`` (פתוח לכל משתמש מחובר), כאשר **הרצת קוד בפועל** זמינה רק ל‑Premium/Admin.

הדגשים החשובים:
- בפרודקשן מומלץ להריץ **רק** בתוך Docker sandbox ולהשאיר ``CODE_EXEC_ALLOW_FALLBACK=false`` (Fail‑Closed).
- לא ללוגג קוד או פלט, רק מטא‑דאטה.

ראו עמוד ייעודי עם אבטחה/מגבלות/Troubleshooting:
- :doc:`/webapp/code-execution`

הצפנת טוקנים (דוגמה)
----------------------

.. code-block:: python

   from cryptography.fernet import Fernet

   def encrypt_token(token: str, key: bytes) -> str:
       return Fernet(key).encrypt(token.encode()).decode()

   def decrypt_token(encrypted_token: str, key: bytes) -> str:
       return Fernet(key).decrypt(encrypted_token.encode()).decode()

CSRF ב‑WebApp
-------------

.. code-block:: python

   from flask_wtf.csrf import CSRFProtect

   app = Flask(__name__)
   app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
   csrf = CSRFProtect(app)

.. _security-nosniff:

סוג התוכן בלי ניחוש — ``X-Content-Type-Options: nosniff``
---------------------------------------------------------------

כל תשובה שהוובאפ מייצר דרך Flask נושאת את הכותרת ``X-Content-Type-Options: nosniff``: עמודים, ‏API, דפי שגיאה, קבצים סטטיים והורדות. היא נוספת במקום אחד, ``_add_nosniff`` ב-``webapp/app.py``, שרשום כ-``after_request``. ב-Flask 3.1.2 גם ``full_dispatch_request`` וגם ``handle_exception`` (ב-``flask/app.py``) מסיימים ב-``finalize_request``, שמריץ את פונקציות ה-``after_request`` — ולכן גם תשובה של מטפל שגיאות מקבלת את הכותרת.

**מה הכותרת עושה.** בלעדיה הדפדפן מנחש את סוג התוכן לפי התוכן עצמו. איתה הוא מאמין לסוג שהשרת הצהיר עליו: הוא מסרב להריץ סקריפט שהסוג שלו אינו JavaScript, ולהחיל גיליון סגנון שהסוג שלו אינו ``text/css`` (Fetch Standard, הסעיף "Should response to request be blocked due to nosniff?").

**למה זה נחוץ כאן.** ``/share/<id>/download`` מגיש כ-``text/plain`` את הטקסט שבעל השיתוף כתב. עמוד באתר שטוען את הכתובת הזו ב-``<script src>`` — למשל דרך HTML שהוזרק לעמוד — מריץ אותה, ו-``script-src 'self'`` לא עוצר את זה, כי הכתובת באמת מהאתר שלנו. ב-8.11.2026, ב-Chrome for Testing 153, הקוד רץ בלי הכותרת, ועם הכותרת הדפדפן סירב: ``Refused to execute script from '…' because its MIME type ('text/plain') is not executable, and strict MIME type checking is enabled.`` המדידה היא ``tests/test_nosniff_browser.py``, עם בקרה שמורידה את הכותרת מאותה תשובה בדיוק.

**נתיב שקבע את הכותרת בעצמו נשאר עם מה שקבע.** ``_add_nosniff`` משתמש ב-``setdefault``, ולכן ``raw_html``, ``public_share_raw_html`` ו-``raw_svg``, שקובעים אותה בעצמם, לא מקבלים עותק שני (``test_a_route_that_sets_the_header_itself_keeps_one_copy`` ב-``tests/test_nosniff.py``).

**מה שומר על הסקריפטים של האתר עצמו.** הסקריפטים וגיליונות הסגנון שהאתר מגיש בעצמו הם קבצים תחת ``webapp/static``, ו-Flask מגיש אותם בסוג שטבלת ``mimetypes`` נותנת לסיומת. ``/sw.js`` (``service_worker_js``) מצהיר על ``application/javascript`` בעצמו. ``test_every_static_script_and_stylesheet_is_served_with_a_type_the_browser_accepts_under_nosniff`` נכשל על קובץ סקריפט או ``.css`` שמוגש בסוג אחר, ו-``tests/test_nosniff_browser.py`` טוען את העורך הציבורי, עמוד שיתוף ועמוד קובץ ובודק שאף סקריפט או גיליון סגנון לא נחסם. **נתיב חדש שמגיש סקריפט או גיליון סגנון שנבנה בזמן ריצה חייב להצהיר על הסוג הנכון:** אחרת הדפדפן יחסום אותו בשקט — הודעה ב-console, ושום דבר בלוגים של השרת.

Rate Limiting (דוגמה)
----------------------

.. code-block:: python

   from functools import wraps
   from time import time

   def rate_limit(max_calls=10, period=60):
       calls = {}
       def decorator(func):
           @wraps(func)
           async def wrapper(update, context):
               user_id = update.effective_user.id
               now = time()
               if user_id not in calls:
                   calls[user_id] = []
               calls[user_id] = [t for t in calls[user_id] if now - t < period]
               if len(calls[user_id]) >= max_calls:
                   await update.message.reply_text("Too many requests!")
                   return
               calls[user_id].append(now)
               return await func(update, context)
           return wrapper
       return decorator

קישורים
-------

- :doc:`environment-variables`
- :doc:`ci-cd`

אבטחת הודעות בטלגרם
---------------------

- HTML Escaping: יש לבצע `escape` לכל תוכן שמגיע מהמשתמש (כולל קוד ושמות קבצים) טרם שליחה כ-HTML.
- Callback Data: להגביל את אורך `callback_data` ל-64 בתים (כולל קידומת). במקרה חריגה:
  - העדיפו שימוש במזהה מסד (`_id`) אם אורך ההודעה מאפשר.
  - אחרת, צרו טוקן קצר (למשל `token_urlsafe(6)` חתוך ל~24 תווים), שמרו מיפוי בטוח ב-`user_data`, והשתמשו ב-`fav_toggle_tok:<token>`.
  - יש להימנע מתווים בעייתיים ולשמור על קידומות יציבות עבור ניתוב ה-handlers.
