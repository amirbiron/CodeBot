/**
 * העורך הציבורי (``/markdown-editor``): הכפתור העגול שמחליף בין הערכה הכהה לבהירה, בלי טעינה מחדש.
 *
 * **מה כבר קרה לפני הקובץ הזה.** שתי הערכות בעמוד, אחת דלוקה ואחת כבויה, והסקריפט שאחריהן (הבלוק ``page_theme_choice`` ב-
 * ``markdown_editor.html``) כבר בחר והדליק לפני הציור הראשון. הוא גם הבעלים של הבחירה: ``window.pageTheme`` — מה לשמור, מה מוצג במכשיר, ומה צריך להציג עכשיו.
 *
 * - **מה נשמר.** רק בחירה ששונה ממה שהמכשיר מציג. לחיצה שמחזירה למצב של המכשיר מוחקת את הבחירה, והעמוד חוזר לעקוב אחריו.
 *   הבחירה נשמרת **לפני** התנועה, ולכן גם תנועה שהדפדפן דילג עליה לא מאבדת אותה.
 * - **מה מתחלף.** צבעי העמוד, הערכה של CodeMirror, והתרשימים. התרשימים מצוירים מחדש רק אחרי שהתנועה נגמרה: הציור עוצר את
 *   העמוד, ובאמצע היא הייתה נתקעת.
 * - **התנועה** היא "נצבע מחדש" ממילון התנועה של המשתמש ב-Ck, והיא שייכת ללחיצה בלבד. שינוי שהגיע מהמכשיר או מטאב אחר
 *   מתחלף מיד: איש לא לחץ כאן, ואין ממה לצאת.
 *
 * הכפתור והקובץ יוצאים רק כששתי הערכות זמינות (``markdown_editor`` ב-``webapp/app.py``).
 * התיעוד: ``docs/webapp/markdown-editor.rst``, הסעיף "הערכה".
 */
(function () {
  'use strict';

  const page = window.pageTheme;
  const button = document.querySelector('[data-md-editor-theme]');
  if (!page || !button) return;
  const root = document.documentElement;
  const shown = () => root.getAttribute('data-page-theme-mode');

  let switchingTimer = null;

  /**
   * מדליק את הערכה שצריך להציג עכשיו, בלי מעברי צבע: ``data-theme-switching`` מכבה אותם (ההסבר ב-``<style>`` של
   * ``markdown_editor.html``). קריאת הצבע של ``body`` מכריחה את הדפדפן לחשב את הצבעים החדשים עוד כשהם כבויים, ולכן אפשר להחזיר
   * אותם מיד אחר כך בלי שיתחילו לרוץ.
   */
  async function apply() {
    clearTimeout(switchingTimer);
    root.setAttribute('data-theme-switching', '');
    try {
      page.show(page.wanted());
      if (window.MarkdownEditorPage) await window.MarkdownEditorPage.syncEditorTheme();
      void getComputedStyle(document.body).color;
    } finally {
      switchingTimer = setTimeout(() => root.removeAttribute('data-theme-switching'), 1);
    }
  }

  // רץ גם כשההחלפה נכשלה באמצע (``finally``): העמוד כבר בצבע החדש, והתרשימים הולכים אחריו ולא אחרי העורך. הכשל עצמו לא נבלע, והדפדפן
  // מדווח עליו.
  function redrawDiagrams() {
    if (window.livePreviewController) window.livePreviewController.redrawDiagrams();
  }

  function applyNow() {
    if (page.wanted() !== shown()) apply().finally(redrawDiagrams);
  }

  button.addEventListener('click', () => {
    const target = shown() === 'dark' ? 'light' : 'dark';
    page.save(target === page.deviceMode() ? 'system' : target);

    const AU = window.AnimUtils;
    if (!document.startViewTransition || !AU || !AU.canAnimate(root)) {
      applyNow();
      return;
    }
    const box = button.getBoundingClientRect();
    const frames = paint(box.left + box.width / 2, box.top + box.height / 2);
    const transition = document.startViewTransition(apply);
    transition.ready.then(
      () => root.animate({ clipPath: frames }, { ...AU.MOTION.themePaint, pseudoElement: '::view-transition-new(root)' }),
      () => { /* הדפדפן דילג על התנועה (טאב מוסתר, או לחיצה נוספת). הערכה מתחלפת בכל זאת; כשל של ``apply`` עצמו עולה מ-``finished``. */ },
    );
    transition.finished.finally(redrawDiagrams);
  });

  window.matchMedia(page.DARK).addEventListener('change', applyNow);
  window.addEventListener('storage', (event) => {
    // ``key`` ריק — טאב אחר מחק את כל האחסון
    if (event.key === page.KEY || event.key === null) applyNow();
  });
  // חזרה עם "אחורה" לעמוד שהדפדפן שמר בזיכרון: הסקריפטים לא רצים שוב, והבחירה או המכשיר יכלו להשתנות בינתיים
  window.addEventListener('pageshow', (event) => { if (event.persisted) applyNow(); });
  // ומה שהשתנה אחרי שהסקריפט ב-head בחר ולפני שהמאזינים נרשמו. כשלא השתנה כלום — לא קורה כלום.
  applyNow();

  /**
   * הצורה שהצבע החדש נחשף בה: כתם שמתחיל בנקודה ``x, y`` וגדל עד שהוא מכסה את כל החלון, עם שוליים גליים כמו של מכחול.
   * מחזיר את הפריים הראשון והאחרון, לאותו מספר נקודות — כך הדפדפן ממלא את מה שביניהם.
   * ``reach`` הוא המרחק לפינה הרחוקה ביותר, ו-1.25 גדול מעומק הגל, ולכן בסוף אף פינה לא נשארת בחוץ. ``phase`` אקראי: אין שתי
   * משיחות זהות.
   */
  function paint(x, y) {
    const POINTS = 240;
    const reach = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
    const phase = Math.random() * 2 * Math.PI;
    const points = Array.from({ length: POINTS }, (_, i) => {
      const angle = (i / POINTS) * 2 * Math.PI;
      const wave = 0.07 * Math.sin(3 * angle + phase) + 0.03 * Math.sin(8 * angle - 2 * phase)
        + 0.008 * Math.sin(21 * angle + 3 * phase);
      return [Math.cos(angle), Math.sin(angle)].map((v) => v * reach * (1.25 + wave));
    });
    const shape = (scale) => `polygon(${points
      .map(([dx, dy]) => `${(x + dx * scale).toFixed(1)}px ${(y + dy * scale).toFixed(1)}px`).join(',')})`;
    return [shape(0), shape(1)];
  }
})();
