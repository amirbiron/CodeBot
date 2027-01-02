:summary: ברוכים הבאים לתיעוד ה-API של CodeKeeper!

.. CodeKeeper documentation master file

.. התווית שמתחת היא העוגן של הכותרת מלפני שינוי השם ל-CodeKeeper (Code Keeper Bot - תיעוד API), כדי שקישור ישן ל-#code-keeper-bot-api ימשיך להגיע לכותרת, לפי docs/versioning-stable-anchors.rst. היא חייבת להיות צמודה לכותרת: הערה ביניהן הייתה מנתקת אותה מהסעיף (PropagateTargets ב-docutils לא מעביר מזהה לאלמנט בלתי נראה).

.. _code-keeper-bot-api:

CodeKeeper - תיעוד API
======================

אתר זה מספק ממשק לניהול קבצי קוד ומסמכי מארקדאון, לוחות פתקים דביקים, וחיבור MCP המאפשר לסוכן ה-AI לעבוד איתם (לקרוא, לחפש ולכתוב בהם) & בוט טלגרם לגיבוי ריפוזיטורי.

.. toctree::
   :maxdepth: 2
   :caption: למפתחים ולסוכני AI:

   quickstart-ai
   quickstart
   quickstart-contrib
   ai-guidelines
   agents/rate-limiting
   doc-authoring
   style-glossary
   versioning-stable-anchors
   whats-new
   architecture
   dev/sticky_notes_extending
   dev/sticky_notes_extending_backend
   dev/sticky_notes_extending_markdown
   dev/sticky_notes_extending_ui
   contributing
   branch-protection-and-pr-rules

.. toctree::
   :maxdepth: 2
   :caption: מדריכים בסיסיים:

   installation
   configuration
   environment-variables
   performance-bible
   performance-scaling
   performance-sticky-notes
   large-files-runbook

.. toctree::
   :maxdepth: 2
   :caption: API Reference:

   api/index
   modules/index
   handlers/index
   services/index
   database/index
   database/indexing
   database/cursor-pagination
   database-schema
   database/detailed-schema

.. toctree::
   :maxdepth: 2
   :caption: עזרה ודוגמאות:

   examples
   testing
   testing-rate-limit-examples
   performance-tests
   ci-cd
   conversation-handlers
   advisor
   troubleshooting
   development
   development/pre-commit
   development/tools
   development/scripts
   development/i18n
   integrations
   mcp-server
   mcp-server-state
   mcp-server-retrieval
   mcp-server-apps
   repository-integrations
   security
   monitoring
   git-lfs
   user/bookmarks
   user/sticky_notes
   user/reminders
   user/my_collections
   user/share_code
   user/github_browse
   user/download_repo
   BOT_TEST_PLAN_CONTAINER

.. toctree::
   :maxdepth: 2
   :caption: זרימות עבודה:

   workflows/index

.. toctree::
   :maxdepth: 2
   :caption: מנועי המערכת:

   engines/overview

.. toctree::
   :maxdepth: 2
   :caption: Edge Cases וטיפול בשגיאות:

   edge-cases

.. note::
   חלק מהפיצ'רים (Bookmarks, Collections, Sticky Notes) זמינים ב‑WebApp בלבד (לא בבוט).
   ראו :doc:`webapp/overview` לפרטים נוספים.

.. toctree::
   :maxdepth: 2
   :caption: איכות וקונבנציות:

   quality/type-safety
   quality/code-normalization
   ARCHITECTURE_LAYER_RULES


.. toctree::
   :maxdepth: 2
   :caption: WebApp:

   webapp/overview
   webapp/code-browser
   webapp/user-interfaces
   webapp/gallery
   webapp/home-page
   webapp/about-page
   webapp/explore-page
   webapp/topic-doc-page
   webapp/markdown-editor
   webapp/styled-export
   webapp/snippet-library
   webapp/caching
   webapp/advanced-caching
   webapp/cache-inspector
   webapp/config-inspector
   webapp/mcp-analytics
   webapp/static-checklist
   webapp/commands-catalog
   webapp/global-search
   webapp/code-execution
   webapp/api-reference
   webapp/bulk-actions
   webapp/editor
   webapp/markdown-folding
   webapp/md-ask
   webapp/md-summary
   markdown_style_guide
   webapp/smooth-scrolling
   webapp/system-modules

.. toctree::
   :maxdepth: 2
   :caption: Frontend > Theming

   webapp/theming_and_css
   webapp/custom_themes_guide
   webapp/language-icons

.. toctree::
   :maxdepth: 2
   :caption: Observability

   observability
   observability/background-jobs-monitor
   observability/observability_dashboard
   observability/query-performance-profiler
   observability/quick_fix_rules
   observability/asyncio-loop-safety
   visual-rule-engine
   observability/coverage_report
   api/ai_explain
   rate-limiting
   observability/guidelines
   logging_schema
   metrics
   resilience
   alerts
   observability/log_based_alerts
   observability/log-aggregator
   sentry
   runbooks/incident-checklist
   runbooks/logging-levels
   runbooks/github_backup_restore
   runbooks/slo

.. toctree::
   :maxdepth: 2
   :caption: פריסה ו-Workers

   deployment/workers

.. toctree::
   :maxdepth: 2
   :caption: ChatOps

   chatops/overview
   chatops/commands
   chatops/observe
   chatops/ratelimit
   chatops/playbooks
   chatops/permissions
   chatops/troubleshooting
   chatops/faq

.. toctree::
   :maxdepth: 2
   :caption: סוכני AI:

   ai-agents/guide
   agents/rate-limiting

.. toctree::
   :maxdepth: 2
   :caption: Observability – Advanced

   observability/events_catalog
   observability/error_codes
   observability/tracing_hotspots
   observability/metrics_promql
   observability/alerts_playbook

סקירה כללית
------------

**CodeKeeper** הוא אתר לניהול קוד & בוט טלגרם המאפשרים:

* 💾 שמירה וניהול של קטעי קוד
* 🔍 חיפוש מתקדם בקוד
* 🎨 הדגשת תחביר לשפות תכנות מרובות
* 📊 סטטיסטיקות שימוש מפורטות
* 🔗 אינטגרציה עם GitHub
* 📦 גיבוי ושחזור נתונים
* 🔐 אבטחה והצפנה
* 📑 סימניות ואוספים - ארגון מתקדם של הקוד
* 📝 פתקים דביקים - הערות ויזואליות
* ⏰ תזכורות - ניהול זמן ומשימות

תכונות עיקריות
---------------

**ניהול קוד:**
   - שמירת קטעי קוד עם מטא-דאטה
   - תמיכה בשפות תכנות מרובות
   - הדגשת תחביר אוטומטית
   - חיפוש וסינון מתקדם

**אינטגרציות:**
   - העלאה ל-GitHub Gist
   - ייצוא לפורמטים שונים
   - שיתוף קוד בקלות

**כלי ניהול:**
   - גיבוי אוטומטי
   - סטטיסטיקות שימוש
   - ניהול משתמשים

**ארגון וניהול אישי:**
   - סימניות (Bookmarks) - סימון נקודות חשובות בקוד
   - אוספים (Collections) - ארגון קבצים לפי נושאים
   - פתקים דביקים (Sticky Notes) - הערות ויזואליות על הקוד
   - מועדפים (Favorites) - סימון קבצים חשובים
   - תזכורות (Reminders) - תזכורות זמן משימות

התחלה מהירה
------------

.. code-block:: python

   from main import create_application
   from config import config
   
   # יצירת אפליקציית הבוט
   app = create_application(config.BOT_TOKEN)
   
   # הפעלת הבוט
   app.run_polling()

דרישות מערכת
-------------

* Python — גרסת המינימום והסיבה לה: :doc:`/installation`
* MongoDB — גרסת המינימום והסיבה לה: :doc:`/installation`
* Telegram Bot API Token
* Redis (אופציונלי, לקאש)

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`