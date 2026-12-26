/**
 * "תעשה סדר" בעורך הציבורי (``/markdown-editor``): כפתור בסרגל ה-MD פותח חלון, "סדר את הטקסט" שולח את הטקסט שבעורך
 * למודל שפה, והתשובה מחליפה אותו. הטקסט הקודם נשמר, ו"שחזר" מחזיר אותו תו בתו.
 *
 * השרת: ``POST /api/markdown-editor/tidy`` (``services/editor_tidy_service.py``) מחזיר את הטקסט המסודר, או ``unchanged`` כשאין
 * מה לשנות; ``POST /api/markdown-editor/ai-use`` סופר שימוש. הכתובות, התקרה על האורך והמכסה מגיעות מהתבנית, ב-``data-`` על
 * הכפתור. המעטפת של החלון — ``utils/agent-dialog.js``.
 *
 * **השימוש נספר רק אחרי שהטקסט הוחלף** (החלטת המשתמש מ-24.12.2026), בבקשה נפרדת בלי הטקסט. לכן כשל, ניתוק, תשובה קטועה,
 * טקסט שאין מה לשנות בו וסגירה באמצע לא נספרים, בלי טיפול מיוחד באף אחד מהם. אם בקשת הספירה נכשלה, השימוש לא נספר, והמספר
 * שבחלון נשאר כמו שהיה.
 *
 * **אין כאן בדיקה של התוכן שחזר.** ההגנה היא "שחזר" (:func:`createRestore`), ולכן הסדר קבוע: קודם שומרים את הטקסט הקודם,
 * ורק אז מחליפים.
 */
(function (root) {
  'use strict';

  /**
   * ההמתנה של הדפדפן לתשובה. ארוכה מהתקרות של השרת — ``TIDY_DEADLINE_SECONDS`` ב-``services/editor_tidy_service.py``
   * והפניות למסד שלפניה (``DB_TIMEOUT_SECONDS`` ב-``services/editor_ai_quota.py``) — כדי שלא תציג כשל על בקשה שהשרת עוד
   * עובד עליה. ``tests/test_editor_tidy_service.py`` משווה ביניהן.
   */
  const TIDY_DEADLINE_MS = 75000;

  /** המפתח של הטקסט הקודם ב-``sessionStorage``. נפרד מהטיוטה (``markdown-editor.js``): ההחלפה דורסת אותה. */
  const RESTORE_KEY = 'markdownEditorRestore.v1';

  /** האירוע ש-``markdown-editor.js`` שולח כשהגולש אישר למחוק את הטקסט — "ניקוי" ו"טען דוגמה". */
  const DISCARDED_EVENT = 'md-editor:text-discarded';

  const formatCount = (n) => n.toLocaleString('he-IL');

  /** האורך בתווים, כמו ``len`` בפייתון: ``length`` של JS סופר אימוג'י כשניים, ואז השרת והדפדפן לא היו מסכימים. */
  const charCount = (text) => Array.from(text).length;

  /**
   * מה כתוב בחלון בכל מצב. ``lead`` — השורה המודגשת, ``note`` — מה שמתחתיה, ``button`` — הכיתוב והפעולה: ``run`` שולח את
   * הטקסט, ולכן הוא הכפתור הראשי, ו-``close`` רק סוגר, ולכן הוא המשני (:data:`BUTTON_CLASSES`).
   * ``login`` — כפתור ההתחברות במקומו, ו-``quota`` — האם להציג כמה נשארו. הנוסחים הם של המשתמש (24.12.2026). ``f`` הם
   * המספרים, שאף אחד מהם לא מוקלד כאן: ``chars``, ``maxChars``, ``limit`` ו-``userLimit``.
   */
  const VIEWS = {
    ready: () => ({
      lead: 'הסוכן יסדר את הטקסט שלך ותקבל את אותו התוכן בעיצוב מסודר ונוח לקריאה',
      note: 'תוכל עדיין לשחזר לתוכן המקורי שלך בלחיצה',
      button: { label: 'סדר את הטקסט', action: 'run' },
      quota: true,
    }),
    running: () => ({ thinking: 'מסדר' }),
    empty: () => ({
      lead: 'אין מה לסדר עדיין. כתבו טקסט בעורך.',
      button: { label: 'חזרה לעורך', action: 'close' },
    }),
    tooLong: (f) => ({
      lead: 'הטקסט ארוך מדי לפעם אחת',
      note: `יש כאן ${formatCount(f.chars)} תווים, ואפשר עד ${formatCount(f.maxChars)} בכל פעם. מקצרים את הטקסט ומנסים שוב. השימוש לא נספר.`,
      button: { label: 'חזרה לטקסט', action: 'close' },
    }),
    guestQuota: (f) => ({
      lead: 'נגמרה לך המכסה היומית',
      note: `ניצלת את ${f.limit} השימושים היומיים שלך כאורח.\nהתחברות חינמית מאפשרת עד ${f.userLimit} שימושים ביום.`,
      login: true,
    }),
    guestCeiling: (f) => ({
      lead: 'נגמרה המכסה היומית למשתמשים לא מחוברים',
      note: `מתחברים בחינם ומקבלים ${f.userLimit} שימושים ליום`,
      login: true,
    }),
    userQuota: (f) => ({
      lead: `ניצלת את ${f.limit} השימושים להיום`,
      note: 'אפשר לחזור לכאן מחר.',
      button: { label: 'סגור', action: 'close' },
    }),
    unchanged: () => ({
      lead: 'הטקסט כבר מסודר, לא היה צורך בשינויים.',
      button: { label: 'סגור', action: 'close' },
    }),
    failed: () => ({
      lead: 'לא הצלחנו לסדר כרגע',
      note: 'הטקסט שלך נשאר כמו שהיה, והשימוש לא נספר.',
      button: { label: 'נסה שוב', action: 'run' },
    }),
  };

  /** המחלקות של שני הכפתורים של המעטפת (``agent-dialog.css``), לפי הפעולה של הכפתור. */
  const BUTTON_CLASSES = Object.freeze({ run: 'agent-dialog-primary', close: 'agent-dialog-secondary' });

  /**
   * המכסה מהשרת, בצורה שהקובץ הזה עובד איתה — או ``null`` כשאין מספר להציג: אדמין, מסד שלא היה זמין בטעינה, או תשובה
   * שאינה בצורה הזו. ``resetsAt`` — מתי מתחיל היום הבא בישראל, לפי השעון של הדפדפן.
   */
  function parseQuota(value, now) {
    if (!value || typeof value !== 'object') return null;
    const { limit, remaining, guest, resets_in: resetsIn } = value;
    if (![limit, remaining, resetsIn].every((n) => Number.isFinite(n)) || typeof guest !== 'boolean') return null;
    return { limit, remaining, guest, resetsAt: now + resetsIn * 1000 };
  }

  /** המכסה כמו שהיא עכשיו: בעמוד שנשאר פתוח אחרי חצות היום התחלף, ולכן שום דבר עוד לא נוצל. */
  function quotaAt(quota, now) {
    return quota && now >= quota.resetsAt ? { ...quota, remaining: quota.limit } : quota;
  }

  const exhaustedView = (quota) => (quota.guest ? 'guestQuota' : 'userQuota');

  /** המצב בפתיחה של החלון, לפי הסדר: עורך ריק, טקסט ארוך מדי, מכסה אישית שנגמרה, מוכן. */
  function viewAtOpen(text, maxChars, quota) {
    if (!text.trim()) return 'empty';
    if (charCount(text) > maxChars) return 'tooLong';
    if (quota && quota.remaining <= 0) return exhaustedView(quota);
    return 'ready';
  }

  /** הסירובים של השרת שיש להם מצב משלהם. כל קוד אחר הוא כשל, וההודעה עליו אחת. */
  const REFUSAL_VIEWS = new Map([
    ['guest_ceiling_reached', 'guestCeiling'], ['text_too_long', 'tooLong'], ['empty_text', 'empty'],
  ]);

  /**
   * מה לעשות עם התשובה: ``{view}`` — מצב להציג, או ``{text}`` — הטקסט המסודר, שמחליף את מה שבעורך. ``data`` הוא הגוף
   * כמו שהגיע, ולכן כל שדה נבדק: רק ``ok: true`` עם טקסט שאינו ריק מחליף משהו.
   */
  function outcomeOf(status, data) {
    const body = data && typeof data === 'object' ? data : {};
    if (status === 200 && body.ok === true) {
      if (body.unchanged === true) return { view: 'unchanged' };
      if (typeof body.text === 'string' && body.text.trim()) return { text: body.text };
      return { view: 'failed' };
    }
    if (body.error === 'daily_quota_reached') return { view: 'quota', quota: body.quota };
    return { view: REFUSAL_VIEWS.get(body.error) || 'failed' };
  }

  // ------------------------------------------------------------------------------------------------
  // "שחזר"
  // ------------------------------------------------------------------------------------------------

  /**
   * הטקסט שהיה בעורך לפני ההחלפה האחרונה, וההודעה "הטקסט הקודם שמור כאן" שבתחתית המסך.
   *
   * **ב-``sessionStorage`` ולא ב-``localStorage``:** הוא נשאר אחרי רענון ונמחק כשסוגרים את הטאב. ב-``localStorage`` ההודעה
   * הייתה חוזרת גם בביקור הבא, ושני טאבים היו דורסים זה לזה את הטקסט. כשהאחסון חסום או מלא, הטקסט נשאר בזיכרון של העמוד
   * (``copy``), וההודעה עובדת עד הרענון — ונרשמת אזהרה בקונסול.
   *
   * נשמר טקסט אחד בכל פעם. מה שמוחק אותו: "שחזר", ✕ בהודעה, ו-:data:`DISCARDED_EVENT`. ההודעה לא נעלמת לפי זמן.
   *
   * ``opts``: ``win``, ``notice`` (ההודעה), ``getText()``, ``setText(text)``.
   */
  function createRestore(opts) {
    const { win, notice } = opts;
    let copy = null;

    function write(text) {
      copy = text;
      try {
        if (text === null) win.sessionStorage.removeItem(RESTORE_KEY);
        else win.sessionStorage.setItem(RESTORE_KEY, text);
      } catch (err) {
        // חסום (``SecurityError``) או מלא (``QuotaExceededError``): העותק שבזיכרון עובד עד הרענון.
        console.warn('[editor-tidy] the previous text is kept in memory only', err);
        forgetStored();
      }
    }

    /** טקסט ישן שנשאר באחסון אחרי כתיבה שנכשלה היה חוזר ברענון במקום החדש. */
    function forgetStored() {
      try {
        win.sessionStorage.removeItem(RESTORE_KEY);
      } catch (_blocked) {
        // אחסון חסום לגמרי — גם אין בו מה למחוק
      }
    }

    function readStored() {
      try {
        return win.sessionStorage.getItem(RESTORE_KEY);
      } catch (err) {
        console.warn('[editor-tidy] sessionStorage is blocked', err);
        return null;
      }
    }

    function show() {
      notice.hidden = false;
      const AU = win.AnimUtils || null;
      if (!AU || !AU.MOTION) return;
      // "הודעה קופצת עם ביטול" מ-``motion-gallery.html``: עולה מתחת לקצה המסך, ונוחתת בקפיץ.
      AU.play([notice], [{ transform: 'translateY(calc(100% + 24px))' }, { transform: 'none' }], AU.MOTION.restoreRise);
      AU.play([notice], [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.restoreFade);
    }

    function discard() {
      write(null);
      notice.hidden = true;
    }

    /** שומר את הטקסט שבעורך, ורק אז מחליף אותו. החלפה שנכשלה מחזירה את העותק שהיה קודם, והחריגה עולה. */
    function replace(next) {
      const before = copy;
      write(opts.getText());
      let replaced = false;
      try {
        opts.setText(next);
        replaced = true;
      } finally {
        if (!replaced) write(before);
      }
      show();
    }

    function restore() {
      if (copy === null) return;
      // העותק נמחק רק אחרי שהטקסט חזר: אם ההחזרה נכשלת, הוא עדיין כאן
      opts.setText(copy);
      discard();
    }

    notice.querySelector('[data-editor-restore-action="restore"]').addEventListener('click', restore);
    notice.querySelector('[data-editor-restore-action="dismiss"]').addEventListener('click', discard);
    win.document.addEventListener(DISCARDED_EVENT, discard);

    copy = readStored();
    if (copy !== null) show();

    return Object.freeze({ replace, restore, discard });
  }

  // ------------------------------------------------------------------------------------------------
  // החלון
  // ------------------------------------------------------------------------------------------------

  /** ``opts``: ``win``, ``button``, ``dialog``, ``restore`` (:func:`createRestore`), ``getText()``. */
  function create(opts) {
    const { win, button, dialog, restore, getText } = opts;
    const part = (name) => dialog.querySelector(`[data-tidy-${name}]`);
    const [leadEl, noteEl, thinkingEl, actionsEl, primaryBtn, loginLink, remainingEl] =
      ['lead', 'note', 'thinking', 'actions', 'primary', 'login', 'remaining'].map(part);
    const { tidyUrl, useUrl } = button.dataset;
    const maxChars = Number(button.dataset.maxChars);
    const userLimit = Number(button.dataset.userLimit);

    let quota = parseQuota(JSON.parse(button.dataset.quota), Date.now());
    let action = 'close';
    let pending = null; // ``{controller, timer}`` של הבקשה שרצה

    function setText(el, text) {
      el.textContent = text || '';
      el.hidden = !text;
    }

    function show(name) {
      const now = quotaAt(quota, Date.now());
      const view = VIEWS[name]({ chars: charCount(getText()), maxChars, userLimit, limit: now ? now.limit : 0 });
      setText(leadEl, view.lead);
      setText(noteEl, view.note);
      const agentUi = win.AgentUi;
      thinkingEl.hidden = !view.thinking;
      thinkingEl.classList.toggle(agentUi.THINKING_CLASS, !!view.thinking);
      // ``thinkingHtml`` הוא תוכן קבוע של הקוד ("מסדר" ונקודות), ולא טקסט של משתמש.
      thinkingEl.innerHTML = view.thinking ? agentUi.thinkingHtml(view.thinking) : '';
      setText(primaryBtn, view.button && view.button.label);
      action = view.button ? view.button.action : 'close';
      Object.entries(BUTTON_CLASSES).forEach(([name, cls]) => primaryBtn.classList.toggle(cls, name === action));
      loginLink.hidden = !view.login;
      setText(remainingEl, view.quota && now ? `נשארו ${now.remaining} מתוך ${now.limit} להיום` : '');
      // בזמן הסידור אין בשורה כלום, ושורה ריקה עדיין מוסיפה את הרווח שלה
      actionsEl.hidden = !!view.thinking;
    }

    /** מה שמקבל את הפוקוס במצב שמוצג: הכפתור שלו, ובזמן הסידור — ✕, שמבטל. */
    const focusTarget = () => [primaryBtn, loginLink].find((el) => !el.hidden)
      || dialog.querySelector('[data-agent-dialog-close]');

    function showAndFocus(name) {
      show(name);
      focusTarget().focus();
    }

    function setQuota(value) {
      const next = parseQuota(value, Date.now());
      if (next) quota = next;
      return next;
    }

    /** מבטל את הבקשה שרצה. התשובה שלה, גם אם כבר בדרך, לא תחליף כלום: ``run`` ממשיך רק כשהיא עדיין ``pending``. */
    function cancel() {
      if (!pending) return;
      pending.controller.abort();
      win.clearTimeout(pending.timer);
      pending = null;
    }

    async function requestTidy(text, signal) {
      const res = await win.fetch(tidyUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ text }),
        signal,
      });
      let data = null;
      try {
        data = await res.json();
      } catch (err) {
        // גוף שאינו JSON — דף שגיאה של ה-proxy, למשל. ``outcomeOf`` מכריע לפי הסטטוס. ביטול ורשת ממשיכים לעלות.
        if (!err || err.name !== 'SyntaxError') throw err;
      }
      return outcomeOf(res.status, data);
    }

    async function run() {
      if (pending) return;
      const text = getText();
      const mine = { controller: new win.AbortController(), timer: null };
      // תקרה אחת על כל הבקשה, כולל קריאת הגוף: ``pending`` חוסם לחיצה נוספת, ובלי תקרה בקשה תקועה הייתה משאירה "מסדר" לנצח.
      mine.timer = win.setTimeout(() => mine.controller.abort(), TIDY_DEADLINE_MS);
      pending = mine;
      showAndFocus('running');
      // מתחיל ככשל, ומתחלף רק בתשובה שהגיעה: גם חריגה לא צפויה בדרך משאירה את החלון במצב "לא הצלחנו", ולא ב"מסדר".
      let outcome = { view: 'failed' };
      try {
        outcome = await requestTidy(text, mine.controller.signal);
      } catch (err) {
        if (pending === mine) console.warn('[editor-tidy] the request failed', err);
      } finally {
        win.clearTimeout(mine.timer);
      }
      if (pending !== mine) return; // החלון נסגר באמצע
      pending = null;
      if (outcome.text === undefined) {
        showOutcome(outcome);
        return;
      }
      // החלון מודאלי, ולכן הטקסט לא אמור להשתנות בזמן ההמתנה; בדפדפן בלי ``showModal`` הוא יכול. התשובה היא על הטקסט שנשלח,
      // ולא דורסת טקסט אחר.
      if (getText() !== text) {
        console.warn('[editor-tidy] the text changed while waiting; the answer was dropped');
        showAndFocus('failed');
        return;
      }
      let replaced = false;
      try {
        restore.replace(outcome.text);
        replaced = true;
      } finally {
        if (!replaced) showAndFocus('failed');
      }
      shell.close();
      countUse();
    }

    function showOutcome({ view, quota: refused }) {
      if (view !== 'quota') {
        showAndFocus(view);
        return;
      }
      const now = setQuota(refused);
      showAndFocus(now ? exhaustedView(now) : 'failed');
    }

    /**
     * מודיע לשרת שהטקסט הוחלף. בלי ``keepalive``: מכסת ה-keepalive של העמוד שמורה לשמירת פתקים (``sendSaveRequest`` ב-
     * ``sticky-notes.js``), ומי שסגר את העמוד מיד אחרי ההחלפה מרוויח שימוש.
     */
    async function countUse() {
      try {
        const res = await win.fetch(useUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          credentials: 'same-origin',
          body: '{}',
        });
        const data = await res.json();
        if (!res.ok) throw new Error(`status ${res.status}`);
        setQuota(data.quota);
      } catch (err) {
        console.warn('[editor-tidy] the use was not counted', err);
      }
    }

    const shell = win.AgentDialog.create({
      win,
      dialog,
      button,
      beforeOpen() {
        // תפריט "התראות" נסגר רק בלחיצה מחוץ לסרגל, והכפתור הזה בתוכו
        if (win.MarkdownToolbar) win.MarkdownToolbar.closeDropdown();
        show(viewAtOpen(getText(), maxChars, quotaAt(quota, Date.now())));
      },
      focusTarget,
      beforeClose: cancel,
    });

    primaryBtn.addEventListener('click', () => {
      if (action === 'run') run();
      else shell.close();
    });

    return Object.freeze({ open: shell.open, close: shell.close, run });
  }

  /** מחבר את הכפתור, החלון וההודעה שבעמוד. בעמוד שבו הכלי לא מוגדר בשרת הם לא מרונדרים, והקובץ לא נטען. */
  function init(win) {
    const doc = win.document;
    const button = doc.querySelector('[data-tidy-open]');
    const dialog = doc.getElementById('editorTidyDialog');
    const notice = doc.querySelector('[data-editor-restore]');
    const textarea = doc.getElementById('codeTextarea');
    if (!button || !dialog || !notice || !textarea) return null;
    const { getEditorContent, setEditorContent } = win.EditorPageUtils;
    const getText = () => getEditorContent(textarea);
    // קבוע של הקוד (``agent-ui.js``), ולכן מותר ב-``innerHTML``
    doc.querySelectorAll('[data-tidy-icon], #editorTidyDialog [data-agent-dialog-icon]').forEach((el) => {
      el.innerHTML = win.AgentUi.SPARKLES_ICON;
    });
    const restore = createRestore({ win, notice, getText, setText: (text) => setEditorContent(text, textarea) });
    return create({ win, button, dialog, restore, getText });
  }

  const api = Object.freeze({
    TIDY_DEADLINE_MS, RESTORE_KEY, DISCARDED_EVENT, VIEWS, BUTTON_CLASSES, REFUSAL_VIEWS,
    charCount, parseQuota, quotaAt, viewAtOpen, outcomeOf, createRestore, create, init,
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.EditorTidy = api;
    if (root.document && root.document.querySelector) init(root);
  }
})(typeof window !== 'undefined' ? window : null);
