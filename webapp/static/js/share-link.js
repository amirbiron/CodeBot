/**
 * **מודאל השיתוף — חלון אחד לשלושת העמודים** (עמוד הקובץ, תצוגת ה-Markdown ותצוגת הדפדפן של קובץ HTML).
 *
 * החלון עצמו נבנה בתבנית (``share_link_modal`` ב-``webapp/templates/components/share_link_modal.html``), והוא נושא את
 * כל מה שהקוד צריך: מזהה הקובץ (``data-share-file-id``) ואיזו תצוגה הקישור פותח (``data-share-view``: ``code``,
 * ``md`` או ``html``). עד דצמבר 2026 החלון והקוד שלו היו כתובים פעמיים — ב-``view_file.html`` וב-``md_preview.html`` —
 * בצבע קבוע שלא התחלף עם הערכה, ותצוגת הדפדפן הייתה מקבלת עותק שלישי.
 *
 * **הבקשה מוצלחת רק כשהשרת אמר.** ``POST /api/share/<file_id>`` (``create_public_share``) מחזיר ``{ok: true, url}``.
 * כל תשובה אחרת — סטטוס שאינו 2xx, גוף שאינו JSON, ``ok`` שאינו ``true``, ``url`` שאינו מחרוזת — היא כשל, והחלון אומר
 * את זה. **עד דצמבר 2026 כשל כזה העתיק את הכתובת של העמוד עצמו** (``window.location.href``), שאורח אינו יכול לפתוח,
 * והודיע "הקישור הועתק!"; ושיתוף בטלגרם שלח אותה. קובץ גדול נכשל כך תמיד, כי ``create_public_share`` משתף רק מ-
 * ``code_snippets`` — ולכן לקובץ גדול אין היום כפתורי שיתוף בכלל (``file.is_large`` בתבניות).
 *
 * **לבקשה יש תקרת זמן משלה** (``REQUEST_DEADLINE_MS``, דרך ``VisiblePoll.deadlineSignal``): בזמן ההמתנה שני הכפתורים
 * כבויים, ובקשה שלא חוזרת — חיבור half-open, שאין לו תקרה בשרת — הייתה משאירה אותם כבויים עד רענון
 * (``wait-without-own-deadline``).
 *
 * **"הועתק ללוח"** (``.fx-copied`` ממילון התנועה של המשתמש — הכרעת המשתמש, דצמבר 2026): האישור קורה על הכפתור שנלחץ.
 * המסגרת שלו מקבלת את צבע ההצלחה של הערכה, האייקון מתחלף ל-✓, ושכבה בצורת הכפתור קופצת ממנו ונעלמת
 * (``MOTION.shareCopied`` ב-``utils/animations.js``). אחרי ``COPIED_HOLD_MS`` החלון נסגר. **ההעתקה יכולה להיחסם** —
 * ``navigator.clipboard.writeText`` נדחה ב-``NotAllowedError`` (MDN, ``Clipboard.writeText``), ואחרי בקשת רשת הלחיצה של
 * המשתמש כבר מאחור. אז הקישור, שכבר נוצר, מוצג בחלון עם כפתור "העתק" — לחיצה חדשה — ולא הולך לאיבוד.
 *
 * **``<dialog>`` שנפתח ב-``showModal()``**, כמו חלון אישור המחיקה של פתק (``sticky-notes.js``): העמוד שמאחוריו אינרטי,
 * והמיקוד אינו יוצא ממנו. ``Escape`` מגיע כ-``cancel``. ``role="dialog"`` כתוב על החלון במפורש, כי מאזין ה-``Escape`` של
 * עמוד הקובץ (``_escapeIsTakenByOpenLayer`` ב-``view_file.html``) מחפש שכבה פתוחה לפי המאפיין הזה — בלעדיו Escape שסוגר
 * את החלון היה גם מחזיר את העמוד אחורה.
 */
(function () {
  'use strict';

  /** ``create_public_share`` כותב מסמך אחד למונגו ומחזיר. 15 שניות — כמו ``FETCH_TIMEOUT_MS`` של בועת התזכורות ב-
   *  ``base.html``, שנגזר שם מהבקשה האיטית ביותר שנמדדה בייצור. */
  const REQUEST_DEADLINE_MS = 15 * 1000;
  /** כמה זמן האישור "הועתק" נשאר על הכפתור לפני שהחלון נסגר. */
  const COPIED_HOLD_MS = 1200;
  /** התצוגות שקישור יכול לפתוח. ``code`` — ``/share/<id>`` כמו שהוא; האחרות מוסיפות ``?view=``, כמו ``public_share``. */
  const VIEWS = Object.freeze({ code: '', md: 'md', html: 'html' });

  /** החלון היחיד בעמוד — ``id`` אחד, ולכן אחד. */
  function dialogEl() {
    return document.getElementById('shareLinkModal');
  }

  /** מה שהחלון נושא: מזהה הקובץ והתצוגה. ``null`` כשאין חלון או שחסר בו מזהה. */
  function target(dialog) {
    if (!dialog) return null;
    const fileId = dialog.getAttribute('data-share-file-id') || '';
    const view = dialog.getAttribute('data-share-view') || 'code';
    if (!fileId || !Object.prototype.hasOwnProperty.call(VIEWS, view)) return null;
    return { fileId, view };
  }

  /** הקישור שהמשתמש מקבל: הכתובת שהשרת החזיר, ועם ``?view=`` כשהקישור פותח תצוגה שאינה הקוד. */
  function linkFor(serverUrl, view) {
    const param = VIEWS[view];
    if (!param) return serverUrl;
    const u = new URL(serverUrl, window.location.origin);
    u.searchParams.set('view', param);
    return u.toString();
  }

  /** כשל שההודעה שלו מיועדת למשתמש. */
  function shareError(message, cause) {
    const err = new Error(message);
    err.userMessage = message;
    if (cause) err.cause = cause;
    return err;
  }

  /**
   * יוצר קישור ומחזיר אותו, או זורק כשל עם ``userMessage``. ``permanent`` — קישור בלי תפוגה.
   * הגוף — כמו שהכפתורים שלחו עד היום, וכמו שהבדיקות שולחות (``tests/test_public_share_page_actions.py``).
   */
  async function requestLink(t, permanent) {
    const poll = window.VisiblePoll;
    const signal = poll && typeof poll.deadlineSignal === 'function'
      ? poll.deadlineSignal(REQUEST_DEADLINE_MS) : undefined;
    let resp;
    try {
      resp = await fetch('/api/share/' + encodeURIComponent(t.fileId), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ type: permanent ? 'permanent' : 'temporary', permanent: !!permanent }),
        signal,
      });
    } catch (err) {
      const late = err && (err.name === 'TimeoutError' || err.name === 'AbortError');
      throw shareError(late ? 'השרת לא ענה בזמן. נסו שוב.' : 'אין חיבור לשרת. נסו שוב.', err);
    }
    let data = null;
    try {
      data = await resp.json();
    } catch (err) {
      // גוף שאינו JSON (דף שגיאה של שרת ביניים) — הסטטוס הוא מה שנשאר לדווח עליו, למטה.
      data = null;
    }
    if (!resp.ok || !data || data.ok !== true || typeof data.url !== 'string' || !data.url) {
      const fromServer = data && typeof data.error === 'string' && data.error ? data.error : '';
      throw shareError(fromServer ? `לא הצלחנו ליצור קישור: ${fromServer}` : 'לא הצלחנו ליצור קישור. נסו שוב.',
        new Error('share create failed: HTTP ' + resp.status));
    }
    return linkFor(data.url, t.view);
  }

  // ── החלון ─────────────────────────────────────────────────────────────────

  /**
   * המצב של החלון. ``gen`` הוא המזהה של הפעולה הנוכחית: הוא עולה בכל פתיחה, בכל סגירה **ובכל פעולה** — בחירת קישור
   * (``choose``) או "העתק" (``copyShown``). כל המשך של פעולה — תשובת השרת, ההעתקה, הטיימר שסוגר את החלון — בודק שהמזהה
   * שלו עדיין הנוכחי, ואחרת אינו נוגע בחלון. עד שזה תוקן ``choose`` לא קיבל מזהה משלו: לחיצה על הכפתור השני בזמן שההעתקה
   * של הראשון עוד רצה התחילה פעולה חדשה, וההעתקה של הראשון סימנה ✓ ודרכה טיימר שסגר את החלון באמצע השנייה — והקישור
   * שלה הלך לאיבוד. ``isOpen`` — פתחנו ועוד לא ניקינו.
   */
  const state = { gen: 0, isOpen: false, busy: false, closeTimer: null, returnFocus: null };

  function parts(dialog) {
    return {
      choices: Array.from(dialog.querySelectorAll('[data-share-permanent]')),
      status: dialog.querySelector('[data-share-status]'),
      fallback: dialog.querySelector('[data-share-fallback]'),
      fallbackInput: dialog.querySelector('[data-share-fallback-input]'),
      fallbackCopy: dialog.querySelector('[data-share-fallback-copy]'),
    };
  }

  function setStatus(p, text, kind) {
    if (!p.status) return;
    p.status.textContent = text || '';
    p.status.setAttribute('data-kind', kind || '');
    p.status.hidden = !text;
  }

  /** הנעילה: בזמן פעולה כל הכפתורים שמתחילים פעולה כבויים — שני הקישורים, ו"העתק" כשהוא מוצג. */
  function setBusy(p, busy) {
    state.busy = busy;
    p.choices.concat(p.fallbackCopy ? [p.fallbackCopy] : []).forEach((b) => { b.disabled = busy; });
  }

  function clearCloseTimer() {
    if (state.closeTimer) { clearTimeout(state.closeTimer); state.closeTimer = null; }
  }

  /** אחרי האישור "הועתק" החלון נסגר — רק אם הפעולה ``op`` עדיין הנוכחית. */
  function closeLater(dialog, op) {
    clearCloseTimer();
    state.closeTimer = setTimeout(() => { if (op === state.gen) close(dialog); }, COPIED_HOLD_MS);
  }

  /** מחזיר את החלון למצב של פתיחה רגילה: בלי הודעה, בלי קישור מוצג, בלי ✓. */
  function reset(dialog) {
    const p = parts(dialog);
    setBusy(p, false);
    setStatus(p, '', '');
    p.choices.concat(p.fallbackCopy ? [p.fallbackCopy] : []).forEach((b) => b.classList.remove('is-copied'));
    if (p.fallback) p.fallback.hidden = true;
    if (p.fallbackInput) p.fallbackInput.value = '';
    clearCloseTimer();
  }

  /**
   * "הועתק ללוח" על הכפתור ``btn``: המצב (``is-copied`` — מסגרת בצבע ההצלחה, ✓) מיד, והתנועה שכבה מעליו — השכבה
   * ``.share-link-ghost`` קופצת למעלה ושמאלה ונעלמת. בלי ``fill: 'forwards'``: השקיפות שלה ב-CSS היא 0, ולכן כשהתנועה
   * נגמרת לא נשאר כלום (הכללים של ``AnimUtils`` ב-``docs/webapp/theming_and_css.rst``). ``AnimUtils.play`` בודק
   * בעצמו "פחות תנועה" (``canAnimate``), ו-``animations.js`` נטען ב-``defer`` — לכן הוא נקרא כאן, בזמן הלחיצה.
   */
  function markCopied(btn) {
    btn.classList.add('is-copied');
    const AU = window.AnimUtils;
    const ghost = btn.querySelector('.share-link-ghost');
    if (!ghost || !AU || typeof AU.play !== 'function' || !AU.MOTION || !AU.MOTION.shareCopied) return;
    const m = AU.MOTION.shareCopied;
    AU.play([ghost], [
      { opacity: m.fromOpacity, transform: 'translate(0, 0)' },
      { opacity: 0, transform: `translate(${-m.lift}px, ${-m.lift}px)` },
    ], m);
  }

  /** הקישור מוצג בחלון, מסומן, עם כפתור "העתק" — כשההעתקה האוטומטית נחסמה. */
  function showFallback(p, url) {
    if (!p.fallback || !p.fallbackInput) return false;
    p.fallbackInput.value = url;
    p.fallback.hidden = false;
    try { p.fallbackInput.focus({ preventScroll: true }); p.fallbackInput.select(); } catch (_) { /* בחירה היא נוחות בלבד */ }
    return true;
  }

  /**
   * בחירה בקישור זמני או קבוע: יצירה, ואז העתקה. **הפעולה נעולה עד שההעתקה נגמרה** — לא רק עד שהשרת ענה — כדי שלחיצה
   * שנייה לא תתחיל פעולה בזמן שההעתקה של הראשונה עוד רצה. הנעילה משתחררת ב-``finally`` בכל מסלול: אחרי כשל ביצירה
   * (אפשר לנסות שוב), אחרי העתקה שנחסמה ("העתק" ליד הקישור צריך להיות לחיץ), ואחרי הצלחה. חלון שנסגר באמצע כבר שחרר
   * אותה בעצמו (``reset`` של ``close``), ולכן פעולה שכבר אינה הנוכחית אינה נוגעת בה.
   */
  async function choose(dialog, btn) {
    const t = target(dialog);
    if (!t || state.busy) return;
    const op = ++state.gen;
    const permanent = btn.getAttribute('data-share-permanent') === 'true';
    const p = parts(dialog);
    reset(dialog);
    setBusy(p, true);
    setStatus(p, 'יוצר קישור…', 'busy');
    try {
      let url;
      try {
        url = await requestLink(t, permanent);
      } catch (err) {
        console.warn('[share-link] create failed:', err && err.cause ? err.cause : err);
        if (op !== state.gen) return;
        setStatus(p, (err && err.userMessage) || 'לא הצלחנו ליצור קישור. נסו שוב.', 'error');
        return;
      }
      if (op !== state.gen) return; // החלון נסגר בזמן ההמתנה: הקישור נוצר, ואין למי להעתיק אותו.
      try {
        await navigator.clipboard.writeText(url);
      } catch (err) {
        console.warn('[share-link] clipboard write failed:', err);
        if (op !== state.gen) return;
        if (showFallback(p, url)) {
          setStatus(p, 'ההעתקה האוטומטית נחסמה. הקישור כאן:', 'info');
        } else {
          setStatus(p, url, 'info');
        }
        return;
      }
      if (op !== state.gen) return;
      markCopied(btn);
      setStatus(p, permanent ? 'הקישור הקבוע הועתק ללוח ✓' : 'הקישור הזמני הועתק ללוח ✓', 'success');
      closeLater(dialog, op);
    } finally {
      if (op === state.gen) setBusy(p, false);
    }
  }

  /** "העתק" ליד הקישור שמוצג — לחיצה חדשה של המשתמש, ולכן ההעתקה מותרת שוב. פעולה משלה, עם אותה נעילה ואותו מזהה. */
  async function copyShown(dialog) {
    const p = parts(dialog);
    if (state.busy || !p.fallbackInput || !p.fallbackInput.value) return;
    const op = ++state.gen;
    clearCloseTimer();
    setBusy(p, true);
    try {
      try {
        await navigator.clipboard.writeText(p.fallbackInput.value);
      } catch (err) {
        console.warn('[share-link] clipboard write failed again:', err);
        if (op !== state.gen) return;
        try { p.fallbackInput.select(); } catch (_) { /* בחירה היא נוחות בלבד */ }
        setStatus(p, 'ההעתקה נחסמה. סמנו את הקישור והעתיקו אותו ידנית.', 'error');
        return;
      }
      if (op !== state.gen) return;
      markCopied(p.fallbackCopy);
      setStatus(p, 'הקישור הועתק ללוח ✓', 'success');
      closeLater(dialog, op);
    } finally {
      if (op === state.gen) setBusy(p, false);
    }
  }

  function close(dialog) {
    if (!dialog) return;
    state.gen += 1;
    state.isOpen = false;
    reset(dialog);
    if (dialog.open) {
      if (typeof dialog.close === 'function') dialog.close();
      else dialog.removeAttribute('open');
    }
    const back = state.returnFocus;
    state.returnFocus = null;
    if (back && typeof back.focus === 'function' && document.contains(back)) {
      try { back.focus({ preventScroll: true }); } catch (_) { /* מיקוד חוזר הוא נוחות בלבד */ }
    }
  }

  function bind(dialog) {
    if (dialog.dataset.shareBound === '1') return;
    dialog.dataset.shareBound = '1';
    parts(dialog).choices.forEach((b) => b.addEventListener('click', () => { choose(dialog, b); }));
    const p = parts(dialog);
    if (p.fallbackCopy) p.fallbackCopy.addEventListener('click', () => { copyShown(dialog); });
    dialog.querySelectorAll('[data-share-close]').forEach((el) => el.addEventListener('click', () => close(dialog)));
    // ``Escape`` (ובקשת סגירה אחרת של הדפדפן) — דרך אותה סגירה, כדי שהמצב יתאפס והמיקוד יחזור.
    dialog.addEventListener('cancel', (ev) => { ev.preventDefault(); close(dialog); });
    // ``cancel`` אינו תמיד ניתן לביטול (MDN, ``cancel`` event: "Platform close requests ... are only cancelable when allowed
    // by user activation"), וחלון שהדפדפן סגר בעצמו עובר כאן את אותו ניקוי. סגירה שלנו כבר ניקתה (``isOpen``), והאירוע
    // שלה — שמגיע אחריה — אינו עושה דבר.
    dialog.addEventListener('close', () => { if (state.isOpen) close(dialog); });
  }

  /** פותח את החלון. ``from`` — האלמנט שהמיקוד חוזר אליו בסגירה (ברירת מחדל: מה שממוקד עכשיו). */
  function open(from) {
    const dialog = dialogEl();
    if (!dialog || !target(dialog)) {
      console.warn('[share-link] no share dialog on this page');
      return false;
    }
    bind(dialog);
    state.gen += 1;
    reset(dialog);
    state.isOpen = true;
    state.returnFocus = from || document.activeElement;
    if (!dialog.open) {
      // ``showModal`` — ראו בראש הקובץ. דפדפן בלי ``showModal`` (הכרעה סטטית על יכולת) — ``open`` רגיל.
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
    }
    const first = parts(dialog).choices[0];
    if (first) { try { first.focus({ preventScroll: true }); } catch (_) { /* מיקוד הוא נוחות בלבד */ } }
    return true;
  }

  /**
   * "שתף בטלגרם": קישור זמני, ואז חלון השיתוף של טלגרם. ``text`` — ההודעה שמעל הקישור. כשל מגיע למשתמש בטוסט
   * (``ckToast`` מ-``toast.js``, שנטען בכל עמוד שיש בו את הכפתור), ולא נשלח במקומו שום קישור אחר.
   */
  async function shareToTelegram(text) {
    const t = target(dialogEl());
    if (!t) {
      console.warn('[share-link] no share dialog on this page');
      return false;
    }
    let url;
    try {
      url = await requestLink(t, false);
    } catch (err) {
      console.warn('[share-link] create for telegram failed:', err && err.cause ? err.cause : err);
      const message = (err && err.userMessage) || 'לא הצלחנו ליצור קישור. נסו שוב.';
      // ``ckToast`` מחזיר ``false`` כשלא הציג כלום — אז ההודעה עוברת ב-``alert``, ולא נבלעת.
      const shown = typeof window.ckToast === 'function' && window.ckToast(message, 'error');
      if (!shown) window.alert(message);
      return false;
    }
    const telegramUrl = `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text || '')}`;
    window.open(telegramUrl, '_blank');
    return true;
  }

  // הכפתורים בעמודים: "העתק קישור" ו"📤 שתף" (``data-share-open``), ו"שתף בטלגרם" (``data-share-telegram``, והערך הוא
  // ההודעה שמעל הקישור — מהתבנית, ולכן בלי מחרוזת JS שנבנית מתוך שם הקובץ). מאזין אחד על המסמך: הכפתור יושב לפני החלון
  // או אחריו, תלוי בעמוד.
  document.addEventListener('click', (ev) => {
    const el = ev.target && typeof ev.target.closest === 'function'
      ? ev.target.closest('[data-share-open], [data-share-telegram]') : null;
    if (!el) return;
    ev.preventDefault();
    if (el.hasAttribute('data-share-telegram')) shareToTelegram(el.getAttribute('data-share-telegram'));
    else open(el);
  });

  window.ShareLink = Object.freeze({ open, shareToTelegram });
})();
