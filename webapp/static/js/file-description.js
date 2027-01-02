/**
 * "הצג עוד" מתחת לתיאור בעמוד הקובץ (``view_file.html``, גם בשיתוף ציבורי).
 *
 * בטלפון התיאור נחתך לשתי שורות ב-CSS (``.file-description``, עד 768 פיקסלים). הסימון מוצג רק כשמשהו באמת נחתך,
 * ולחיצה פותחת את התיאור במקום וסוגרת אותו. במסך רחב אין חיתוך, ולכן גם אין סימון.
 *
 * ``window.FileDescription.sync()`` — לקרוא אחרי ששינו את הטקסט מבחוץ (``saveDescription`` ב-``view_file.html``).
 */
(function () {
  'use strict';

  function setup() {
    const text = document.getElementById('fileDescriptionText');
    const more = document.getElementById('fileDescriptionMore');
    if (!text || !more) return;

    /** האנימציה שרצה עכשיו, או ``null``. */
    let running = null;

    const setOpen = (open) => {
      text.classList.toggle('is-expanded', open);
      more.setAttribute('aria-expanded', String(open));
      more.textContent = open ? 'הצג פחות' : 'הצג עוד';
    };

    /**
     * האם התיאור נחתך — נבדק תמיד במצב הסגור, גם כשהוא פתוח עכשיו: כשהמסך הסתובב ואין יותר מה לחתוך, אין גם "הצג
     * פחות". המדידה היא של הפריסה, ולכן האנימציה יורדת לפניה. המצב הפתוח חוזר באותו קטע קוד, לפני שמשהו מצויר.
     */
    const sync = () => {
      if (running) running.cancel();
      const wasOpen = text.classList.contains('is-expanded');
      text.classList.remove('is-expanded');
      const cut = text.scrollHeight > text.clientHeight + 1;
      setOpen(wasOpen && cut);
      more.hidden = !cut;
    };

    more.addEventListener('click', () => {
      const flip = () => setOpen(!text.classList.contains('is-expanded'));
      const AU = window.AnimUtils;
      if (!AU || !AU.animateHeight) {
        flip();
        return;
      }
      running = AU.animateHeight(text, flip, Object.assign({ clip: true }, AU.MOTION.fileDescFold));
    });

    window.FileDescription = Object.freeze({ sync });
    sync();
    window.addEventListener('resize', sync);
    // הגופן מגיע אחרי הציור הראשון, והוא קובע כמה שורות יש.
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(sync);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
})();
