/**
 * **ההודעה "אין חיבור לשרת" בעמודי המסמך** — ``/upload`` ו-``/edit/<file_id>``.
 *
 * הרכיב, הטקסטים והקצב — ``offline-notice.js``. מה שכאן הוא מה שייחודי לעמודים האלה: **איך יודעים שיש ניתוק, ואיפה ההודעה
 * יושבת.** ההודעה שייכת לעריכה: היא מופיעה רק כשיש בטופס שינוי שלא נשמר (``collectFormState`` ב-``EditorPageUtils`` — בעריכה,
 * כל הבדל ממה שנטען מהשרת; בהעלאה, כל תוכן, כי הקובץ עוד לא בשרת), ואין חיבור.
 *
 * **הבדיקה.** בעמודים האלה אין בקשות לשרת עד "שמור", ולכן הם שואלים בעצמם — ``GET /healthz``, רק כל עוד יש שינוי שלא נשמר.
 * ``/healthz`` פטור מהגבלת הקצב, ומחזיר 503 כשהמסד אינו זמין, כלומר גם כשהשמירה הייתה נכשלת. השרשרת היא ``VisiblePoll``
 * (בקשה אחת בכל רגע, תקרת זמן לכל בקשה, ולשונית מוסתרת אינה שואלת), אבל **ניתוק אינו מדווח בה ככשל**: אחרי ``ctx.fail``, או
 * חריגה שיוצאת מ-``run``, היא מכפילה את ההמתנה בכל פעם, וזה היה דוחה את הגילוי שהשרת חזר. לכן ``run`` תופס את הבקשה שלא
 * הושלמה בעצמו, ומחזיר המתנה קצרה וקבועה בזמן ניתוק.
 *
 * - בקשה שלא הושלמה, או סטטוס ש-``CkOfflineNotice.isDisconnectStatus`` מכיר — ניתוק.
 * - 2xx — יש חיבור: אחרי ניתוק, "מחובר שוב · אפשר לשמור".
 * - כל סטטוס אחר — השרת ענה, ולכן "אין חיבור לשרת" אינו נכון: ההודעה יורדת, בלי "אפשר לשמור".
 *
 * **המקום.** שלושה מקומות, וההודעה יושבת בראשון שנראה כולו על המסך ויש בו רוחב, בגרסה של שורה אחת (``is-row``):
 *
 * 1. הצד השמאלי של הסרגל של Live Preview (``.split-toolbar`` — מוסתר כשאין ``preview-enabled``, ובמסך צר הלשוניות תופסות
 *    אותו).
 * 2. השורה של "עורך פשוט" (``.editor-switcher-row``, נבנית ב-``editor-manager.js``), בשטח הריק שמשמאל לכפתורים — צמודה
 *    לכפתורים, כי ההודעות הזמניות ("כל הקוד סומן", ``.editor-info-status``) צפות בקצה השני של אותו שטח. כשאחת מהן מוצגת היא
 *    נחשבת תפוסה, ולכן השתיים לא מכסות זו את זו.
 * 3. למטה: בעריכה — בשורת השמירה (``.save-actions``), באמצע, בין "ביטול" לפרטי הטיוטה; בהעלאה — בצד השמאלי של "או העלה
 *    קובץ". שדה בחירת הקובץ ברוחב מלא, ולכן גם הצד השמאלי שלו לחיץ: ההודעה אינה חוסמת (``pointer-events: none``).
 *
 * אף מקום אינו נראה, או שאין באף אחד מספיק רוחב — לא מציגים: לא מקטינים ולא חותכים. ההודעה צפה (``absolute``) ואינה נכנסת
 * לזרימה, ולכן היא לא מזיזה את הכפתורים ולא את העורך — הודעה שתפסה מקום בשורה של "עורך פשוט" הורידה את העורך עד 31
 * פיקסלים. בפס "הוסף קישור למקור" אין מקום: לחיצה עליו פותחת שם שדה על כל השורה.
 *
 * נטען עם ``defer`` אחרי ``editor-page-utils.js``, ``file-form-manager.js`` ו-``offline-notice.js`` (``VisiblePoll`` נטען ב-head
 * של ``base.html``). שום דבר אינו רץ לפני ``DOMContentLoaded``.
 */
(function () {
  'use strict';

  //: כל כמה זמן נבדק החיבור, כל עוד יש שינוי שלא נשמר ואין ניתוק.
  const CHECK_EVERY_MS = 10 * 1000;
  //: כל כמה זמן נבדק החיבור בזמן ניתוק — קבוע, כדי לגלות מהר שהשרת חזר. הוא גם הרצפה של השרשרת.
  const CHECK_OFFLINE_MS = 3 * 1000;
  //: תקרת הזמן של כל בדיקה. בשרת אין תקרה, וחיבור שנתקע אינו מחזיר שום תשובה.
  const CHECK_TIMEOUT_MS = 5 * 1000;
  //: כמה זמן אחרי הקלדה נבדק אם יש שינוי — כמו הטיוטה, הקריאה של כל הקוד אינה רצה בכל הקשה.
  const DIRTY_CHECK_DELAY_MS = 300;
  const HEALTH_URL = '/healthz';

  //: מה שתופס מקום בשורה של "עורך פשוט". ``.editor-info-status`` — ההודעה הזמנית, כשהיא מוצגת.
  const EDITOR_ROW_BLOCKS = 'button, .md-toolbar-group, .code-tools-group, .editor-info-primary, .editor-info-status';

  /**
   * **מה התוכן של שדה הקובץ תופס** — הכפתור והטקסט שלידו, בצד שבו הם מצוירים (בעמוד מימין לשמאל — מימין). השדה עצמו ברוחב
   * מלא, אבל הצד השני שלו ריק. הרוחב נמדד פעם אחת, משדה זהה ברוחב טבעי. **כשנבחר קובץ** מוצג שמו, שאורכו אינו ידוע מראש,
   * ולכן כל השדה נחשב תפוס, וההודעה לא תכסה את השם.
   */
  function fileInputBlock(input, cache) {
    const r = input.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return null;
    if (input.files && input.files.length) return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
    if (cache.width === undefined) {
      const probe = input.cloneNode(false);
      probe.removeAttribute('id');
      probe.removeAttribute('name');
      probe.setAttribute('aria-hidden', 'true');
      probe.tabIndex = -1;
      Object.assign(probe.style, { position: 'absolute', visibility: 'hidden', width: 'auto' });
      input.parentElement.appendChild(probe);
      cache.width = probe.getBoundingClientRect().width;
      probe.remove();
    }
    const width = Math.min(r.width, cache.width);
    return getComputedStyle(input).direction === 'rtl'
      ? { left: r.right - width, top: r.top, right: r.right, bottom: r.bottom }
      : { left: r.left, top: r.top, right: r.left + width, bottom: r.bottom };
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const form = document.getElementById('editForm') || document.getElementById('uploadForm');
    if (!form) return;
    const api = window.CkOfflineNotice;
    const Poll = window.VisiblePoll;
    const utils = window.EditorPageUtils;
    if (!api || !Poll || !utils) {
      console.warn('[offline-notice] offline-notice.js, visible-poll.js or editor-page-utils.js is missing; no connection notice on this page');
      return;
    }
    const editing = form.id === 'editForm';
    const fields = utils.formFields();
    // **"כמו בשרת" — מה שהתבנית רינדרה** (``loadedFormState``), ולא מה שבטופס אחרי שהעמוד עלה: עד שמנהל הטופס עולה
    // (``waitFor`` שמתחת) המשתמש כבר יכול להקליד, ומה שהקליד היה נבלע בבסיס — ושינוי לא היה נחשב שינוי. **חוץ מהשפה:** מנהל הטופס
    // מזהה אותה מהשם כשהוא עולה (``LanguageDetector.autoDetect('initial')`` ב-``file-form-manager.js``) — שינוי של המערכת ולא
    // של המשתמש — ולכן היא נלקחת אחריו.
    const loaded = editing ? utils.loadedFormState(fields) : null;
    await utils.waitFor(() => window.fileFormManager, { timeoutMs: 2500, intervalMs: 100 });
    const baseline = editing
      ? JSON.stringify(Object.assign(loaded, { language: utils.collectFormState(fields).language }))
      : null;
    // **בהעלאה גם קובץ שנבחר ב"או העלה קובץ" הוא שינוי** — השרת יקרא ממנו את התוכן בשמירה. (תמונות שצורפו אינן נספרות —
    // הכרעת המשתמש.)
    const codeFile = editing ? null : form.querySelector('input[name="code_file"]');
    const isDirty = () => {
      const state = utils.collectFormState(fields);
      if (editing) return JSON.stringify(state) !== baseline;
      return utils.hasFormContent(state) || !!(codeFile && codeFile.files && codeFile.files.length);
    };

    const fileCache = {};
    const slots = () => {
      const out = [];
      const toolbar = form.querySelector('.split-toolbar');
      if (toolbar) {
        out.push({ key: 'live-preview', container: toolbar, anchor: toolbar, blocks: Array.from(toolbar.children), align: 'left' });
      }
      const row = form.querySelector('.editor-switcher-row');
      if (row) {
        out.push({
          key: 'editor-row',
          container: row,
          anchor: row.querySelector('.btn-switch-editor') || row,
          blocks: Array.from(row.querySelectorAll(EDITOR_ROW_BLOCKS)),
          align: 'right',
        });
      }
      if (editing) {
        const save = form.querySelector('.save-actions');
        if (save) {
          out.push({
            key: 'save', container: save, anchor: save.querySelector('.primary-actions') || save,
            blocks: Array.from(save.children), align: 'center',
          });
        }
      } else {
        const input = form.querySelector('input[name="code_file"]');
        const area = input && input.parentElement;
        if (area) {
          const blocks = Array.from(area.children).filter((el) => el !== input);
          const content = fileInputBlock(input, fileCache);
          if (content) blocks.push(content);
          out.push({ key: 'file', container: area, anchor: input, blocks, align: 'left' });
        }
      }
      return out;
    };

    const notice = api.create({ surface: 'doc', variant: 'row', locate: api.slotLocator(slots) });

    let chain = null;
    const run = async (ctx) => {
      let status = 0;
      // **רק הבקשה בתוך ה-``try``** — חריגה ממנה היא בקשה שלא הושלמה (רשת, תקרת זמן), כלומר ניתוק. באג בהמשך אינו נקרא כאן
      // "אין חיבור" (R10), והוא עולה ל-``VisiblePoll``, שרושם אותו.
      try {
        const resp = await fetch(HEALTH_URL, ctx.fetchOptions());
        status = resp.status;
      } catch (_) {
        // לא נרשם: בזמן ניתוק זה קורה כל ``CHECK_OFFLINE_MS``, וההודעה עצמה היא הדיווח.
        status = 0;
      }
      if (!ctx.isCurrent()) return ctx.stale();
      // **גם ניתוק הוא ניסיון שהצליח** מבחינת השרשרת: הוא ענה על השאלה. ``ctx.fail`` היה מכפיל את ההמתנה, וגילוי שהשרת חזר
      // היה נדחה — ההמתנה כאן קבועה (``CHECK_OFFLINE_MS``), ו-``succeeded`` מאפס מונה שרק באג (חריגה מ-``run``) מקדם.
      ctx.succeeded();
      if (status === 0 || api.isDisconnectStatus(status)) {
        notice.offline();
        return CHECK_OFFLINE_MS;
      }
      if (status >= 200 && status < 300) notice.reconnected();
      else notice.dismiss();
      return CHECK_EVERY_MS;
    };

    const stop = () => {
      if (chain) { chain.destroy(); chain = null; }
      notice.dismiss();
    };

    // **השינוי הוא מה שמדליק את הבדיקה.** בלי שינוי — אין שרשרת, ואם ההודעה מוצגת (המשתמש החזיר את מה שכתב) היא יורדת.
    const refresh = () => {
      if (!isDirty()) { stop(); return; }
      if (chain) return;
      chain = Poll.create({
        name: 'offline-notice',
        minMs: CHECK_OFFLINE_MS,
        maxMs: 60 * 1000,
        fetchTimeoutMs: CHECK_TIMEOUT_MS,
        windowFocus: true,
        run,
      });
      chain.start();
    };
    const refreshSoon = utils.debounce(refresh, DIRTY_CHECK_DELAY_MS);
    // ``input`` ו-``change`` בלכידה על הטופס תופסים את כל השדות, ואת העורך (CodeMirror ו-textarea) — ו-``click``, כי שחזור
    // טיוטה ("שחזר טיוטה") כותב לשדות בלי אירוע.
    for (const type of ['input', 'change', 'click']) form.addEventListener(type, refreshSoon, true);
    // האינטרנט נפל או חזר אצל המשתמש — לבדוק עכשיו, ולא לחכות לבדיקה הבאה. ``online`` אינו ראיה שיש חיבור, ולכן רק בודקים.
    const checkNow = () => { if (chain) chain.pollNow(); };
    window.addEventListener('offline', checkNow);
    window.addEventListener('online', checkNow);
    refresh();
  });
})();
