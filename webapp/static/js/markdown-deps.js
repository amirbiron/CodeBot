/**
 * markdown-deps.js — טעינת הספריות של תצוגת ה-Markdown, לפי צורך: הבאנדל המקומי ``md_preview.bundle.js``
 * (markdown-it עם כל התוספים, highlight.js ו-KaTeX — ``webapp/static_build/md-preview-entry.js``), ובנפרד
 * ``mermaid.bundle.js`` (``mermaid-entry.js``), שנטען רק כשיש תרשים לצייר.
 *
 * מי טוען דרכו: דפדפן הקוד (``repo-browser.js``), הכרטיסים המרונדרים בחיפוש הגלובלי של עמוד הקבצים (``global_search.js``,
 * בחיפוש הראשון שצריך), עמודי העורך (``LivePreviewController`` ב-``live-preview.js``, כשהתצוגה מוצגת), והייצוא לקובץ
 * (``renderForExport``). עמוד הקובץ ועמוד קישור השיתוף טוענים את הבאנדל בתגית (``_live_preview_scripts.html``), ותצוגת
 * המסמך (``md_preview.html``) בטוען שלה — ושלושתם לוקחים מכאן רק את Mermaid.
 *
 * חושף ארבע פונקציות גלובליות. שתי הראשונות באותם שמות שהיו ב-``repo-browser.js``; הקוראים, וגם
 * ``tests/repo-browser-notes.test.js``, פונים אליהן בשם החשוף:
 *
 * - ``loadMarkdownDependencies()`` — טוען את הבאנדל, אם הוא עוד לא רץ.
 * - ``ensureHighlightJsLoaded()`` — מוודא ש-highlight.js זמין, ובלעדיו טוען את הבאנדל.
 * - ``loadMermaid()`` — טוען את Mermaid ואת התצורה שלו באתר (``window.mermaidSiteConfig``), אם הם עוד לא רצו.
 * - ``warmMarkdownDependencies()`` — מוריד את הבאנדל למטמון של הדפדפן בלי להריץ אותו (ההסבר ליד הפונקציה).
 *
 * **הבאנדל ישירות, בלי CDN.** התצוגה צריכה את markdown-it יחד עם התוספים שלו, ו-markdown-it
 * מ-CDN מגיע בלעדיהם: בלי הערות, בלי תרשימים ובלי נוסחאות, ובלי שום שגיאה. קודם הבאנדל
 * נטען רק כגיבוי, כשהטעינה מה-CDN נכשלה.
 *
 * **הכתובות נגזרות מהתגית של הקובץ הזה:** אותה תיקייה ואותו ``?v=``. כך התבנית קובעת את
 * הגרסה במקום אחד, והבאנדל מתחלף יחד עם הקוד שטוען אותו (``SEND_FILE_MAX_AGE_DEFAULT`` הוא
 * שנה). אין כתובת בלי גרסה כגיבוי. כשאי אפשר לדעת את הכתובת, הטעינה נדחית במפורש.
 */
(function () {
  'use strict';

  const BUNDLE_FILE = 'md_preview.bundle.js';
  const MERMAID_FILE = 'mermaid.bundle.js';

  // הדדליין של כל המתנה כאן: לבאנדל, ל-Mermaid ולהורדה השקטה. הוא לא נועד לקצר המתנה איטית. הוא שם כדי
  // שבקשה שנתקעה לא תחזיק את הטעינה לנצח. נקבע ב-7.10.2026, כשהכול היה בקובץ אחד: 1,080,562 בתים דחוסים,
  // שנטענו ורצו ב-23.5 שניות ב-400kbps, השהיה של 400ms ו-CPU איטי פי 4 — והדדליין הוא בערך פי 2.5 מזה. מאז
  // הקובץ פוצל וכווץ, וכל אחד משני החלקים קטן ממה שנמדד אז.
  const BUNDLE_DEADLINE_MS = 60000;

  // ``currentScript`` מצביע על התגית רק בזמן שהקובץ רץ בפעם הראשונה, ולכן הכתובת נקבעת
  // כאן ולא בזמן הקריאה. במודול ``currentScript`` אינו מצביע על התגית, ואז אין כתובת.
  const ownSrc = (document.currentScript && document.currentScript.src) || null;

  function urlBesideOwnTag(file) {
    if (!ownSrc) {
      return null;
    }
    const ownUrl = new URL(ownSrc);
    const url = new URL(file, ownUrl);
    url.search = ownUrl.search;
    return url.href;
  }

  const bundleSrc = urlBesideOwnTag(BUNDLE_FILE);
  const mermaidSrc = urlBesideOwnTag(MERMAID_FILE);

  function hljsIsReady() {
    return !!window.hljs && typeof window.hljs.highlightElement === 'function';
  }

  // markdown-it ו-highlight.js מוגדרים יחד בסוף הבאנדל.
  function bundleIsReady() {
    return typeof window.markdownit === 'function' && hljsIsReady();
  }

  // שניהם מוגדרים יחד, ב-``mermaid-entry.js``.
  function mermaidIsReady() {
    return !!window.mermaid && typeof window.mermaidSiteConfig === 'function';
  }

  // התגיות שהטוען הוסיף לעמוד, לפי כתובת.
  const scripts = new Map();

  /**
   * מוסיף תגית script לכתובת, אם עוד אין, ומחכה עד שהיא רצה ו-``isReady`` מחזיר אמת.
   *
   * קריאות לאותה כתובת חולקות תגית אחת, כלומר בקשה אחת, וכל קריאה מחכה עם דדליין משלה.
   * כשהדדליין עובר ההמתנה נדחית אבל התגית נשארת, כי הבקשה עוד יכולה להסתיים. הקריאה הבאה
   * מחכה לאותה תגית ולא מורידה שוב. תגית שנכשלה, או שרצה בלי להגדיר את מה שחיכו לו, יורדת
   * מהעמוד. אחרת הקריאה הבאה הייתה מחכה לתגית מתה עד הדדליין, ולא הייתה מנסה שוב באמת.
   */
  function loadScript(src, isReady, deadlineMs) {
    if (isReady()) {
      return Promise.resolve();
    }
    let script = scripts.get(src);
    if (!script) {
      const added = document.createElement('script');
      added.src = src;
      const drop = () => {
        added.remove();
        if (scripts.get(src) === added) {
          scripts.delete(src);
        }
      };
      added.addEventListener('error', drop, { once: true });
      added.addEventListener('load', () => {
        if (!isReady()) {
          drop();
        }
      }, { once: true });
      scripts.set(src, added);
      document.head.appendChild(added);
      script = added;
    }

    const tag = script;
    return new Promise((resolve, reject) => {
      const onLoad = () => settle(isReady() ? null : new Error(`script_not_ready:${src}`));
      const onError = () => settle(new Error(`script_load_failed:${src}`));
      const timeoutId = setTimeout(() => settle(new Error(`script_load_timeout:${src}`)), deadlineMs);
      function settle(error) {
        clearTimeout(timeoutId);
        tag.removeEventListener('load', onLoad);
        tag.removeEventListener('error', onError);
        if (error) {
          reject(error);
        } else {
          resolve();
        }
      }
      tag.addEventListener('load', onLoad);
      tag.addEventListener('error', onError);
    });
  }

  async function loadMarkdownDependencies() {
    if (!bundleIsReady()) {
      if (!bundleSrc) {
        throw new Error('markdown_bundle_url_unknown');
      }
      await loadScript(bundleSrc, bundleIsReady, BUNDLE_DEADLINE_MS);
    }
  }

  async function ensureHighlightJsLoaded() {
    if (!hljsIsReady()) await loadMarkdownDependencies();
  }

  async function loadMermaid() {
    if (!mermaidIsReady()) {
      if (!mermaidSrc) {
        throw new Error('mermaid_bundle_url_unknown');
      }
      await loadScript(mermaidSrc, mermaidIsReady, BUNDLE_DEADLINE_MS);
    }
  }

  let warmed = false;

  /**
   * ההורדה השקטה: מביא את הבאנדל למטמון של הדפדפן, בעדיפות נמוכה ובלי להריץ אותו, כדי שהטעינה עצמה תהיה מהירה כשיצטרכו
   * אותו. פעם אחת בעמוד, וכשהבאנדל כבר רץ או כבר נטען — כלום.
   *
   * **``fetch`` ולא ``<link rel="prefetch">``**, שכבוי כברירת מחדל ב-Safari (https://caniuse.com/link-rel-prefetch). הגוף נקרא
   * עד הסוף, כדי שהבקשה תסתיים ותישמר במטמון. ``priority`` הוא תוספת: דפדפן שלא מכיר אותו מתעלם ממנו. שהטעינה שאחריה לא מורידה
   * שוב נמדד בכרומיום ב-``tests/test_editor_on_demand_browser.py``; ב-Safari זה לא נמדד, ושם לכל היותר הקובץ יורד פעמיים.
   *
   * **כשל כאן אינו כשל של התצוגה:** הטעינה עצמה (``loadMarkdownDependencies``) תוריד את הקובץ כרגיל, ולכן הוא נרשם בקונסול
   * ולא מגיע לקורא. ולא לקרוא לה מעמוד קישור השיתוף: ה-CSP שלו חוסם ``fetch`` (``styled_share_page_csp``).
   */
  function warmMarkdownDependencies() {
    if (warmed || !bundleSrc || bundleIsReady() || scripts.has(bundleSrc)) {
      return;
    }
    // הדדליין: הטעינה עצמה יכולה להצטרף לבקשה הזו, ובקשה תקועה לא תחזיק אותה. בדפדפן בלי ``AbortSignal.timeout`` הבקשה בלי תקרה.
    const signal = typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function'
      ? AbortSignal.timeout(BUNDLE_DEADLINE_MS)
      : undefined;
    warmed = true;
    fetch(bundleSrc, { priority: 'low', signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`http_${response.status}`);
        }
        return response.arrayBuffer();
      })
      .catch((err) => {
        console.warn('markdown-deps: ההורדה המוקדמת של ספריית ה-Markdown נכשלה; היא תיטען כשהתצוגה תוצג', err);
      });
  }

  window.loadMarkdownDependencies = loadMarkdownDependencies;
  window.ensureHighlightJsLoaded = ensureHighlightJsLoaded;
  window.loadMermaid = loadMermaid;
  window.warmMarkdownDependencies = warmMarkdownDependencies;
})();
