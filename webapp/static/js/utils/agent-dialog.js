/**
 * המעטפת של חלון ששולח בקשה לסוכן — הפתיחה, הצמיחה מהכפתור והסגירה — במקום אחד.
 *
 * שני צרכנים: "סכם את המסמך" בתצוגת ה-Markdown (``md-summary.js``) ו"תעשה סדר" בעורך הציבורי (``editor-tidy.js``). כל
 * אחד מביא את מה שבתוך החלון; ה-HTML של המעטפת הוא המאקרו ``agent_dialog`` (``templates/components/agent_dialog.html``),
 * והעיצוב ב-``css/agent-dialog.css``. עד 25.12.2026 שלושתם ישבו בתוך "סכם".
 *
 * **``<dialog>`` שנפתח ב-``showModal()``**: הוא נכנס לשכבה העליונה של הדפדפן — גם מעל "מסך מלא", שהוא Fullscreen API —
 * עם הפוקוס כלוא בתוכו ושאר העמוד אינרטי, ו-Escape שולח ``cancel``.
 */
(function (root) {
  'use strict';

  /**
   * ``opts``:
   *
   * - ``win``, ``dialog`` (ה-``<dialog>``), ``button`` (הכפתור שפותח, ושהחלון צומח ממנו).
   * - ``beforeOpen()`` — רשות. רץ לפני שהחלון נפתח, כדי שהתוכן כבר יהיה במקומו כשמודדים אותו לצמיחה.
   * - ``focusTarget()`` — רשות. האלמנט שמקבל את הפוקוס בפתיחה.
   * - ``beforeClose()`` — רשות. רץ בכל סגירה, רגע לפניה: המקום לבטל בקשה שרצה.
   * - ``animUtils`` — רשות; בלעדיו ``win.AnimUtils``, ברגע הפתיחה (הוא נטען עם ``defer``).
   *
   * מחזיר ``{open, close, isOpen}``.
   */
  function create(opts) {
    const { win, dialog, button } = opts;

    const isOpen = () => dialog.open;

    /**
     * החלון "צומח" מהכפתור אל מקומו (``AnimUtils.morphFromRect`` וה-``MOTION.morph*``, כמו "קבצים אחרונים" ב-
     * ``base.html``) — FLIP Dialog של finesse, שהמשתמש בחר. בלי ``AnimUtils``, או כשביקשו פחות תנועה (``canAnimate``), הוא
     * נפתח בלי תנועה. הסגירה מיידית. דפדפן בלי ``showModal`` (הכרעה סטטית על יכולת) פותח אותו כ-``open`` רגיל.
     */
    function open() {
      if (isOpen()) return;
      const fromRect = button.getBoundingClientRect();
      if (opts.beforeOpen) opts.beforeOpen();
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
      const AU = opts.animUtils || win.AnimUtils || null;
      if (AU && typeof AU.canAnimate === 'function' && AU.canAnimate(dialog) && fromRect.width && fromRect.height) {
        const radius = parseFloat(win.getComputedStyle(button).borderTopLeftRadius) || 0;
        AU.morphFromRect(dialog, fromRect, radius, AU.MOTION.morph);
        AU.play(Array.from(dialog.children), [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.morphContent);
      }
      const target = opts.focusTarget ? opts.focusTarget() : null;
      if (target) target.focus();
    }

    function close() {
      if (!isOpen()) return;
      if (opts.beforeClose) opts.beforeClose();
      if (typeof dialog.close === 'function') dialog.close();
      else dialog.removeAttribute('open');
      button.focus();
    }

    button.addEventListener('click', (event) => {
      event.preventDefault();
      open();
    });
    dialog.querySelectorAll('[data-agent-dialog-close]').forEach((el) => el.addEventListener('click', close));
    // Escape: הדפדפן שולח ``cancel`` וסוגר בעצמו. הסגירה עוברת דרך ``close``, כדי שגם ``beforeClose`` ירוץ.
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault();
      close();
    });
    // לחיצה על הרקע שמאחורי החלון: היעד הוא ה-``<dialog>`` עצמו — לחיצה בתוך החלון נוחתת על ``.agent-dialog-panel`` או על
    // מה שבתוכו, שממלאים אותו.
    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) close();
    });

    return Object.freeze({ open, close, isOpen });
  }

  const api = Object.freeze({ create });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.AgentDialog = api;
  }
})(typeof window !== 'undefined' ? window : null);
